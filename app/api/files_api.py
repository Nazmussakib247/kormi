"""Routes for documents and questions about them. main.py adds them behind the owner's login."""

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select

from app.ai.llm import LLMError
from app.db import Candidate, Document, Job, Passage
from app.office import answers, documents, hiring


class DocumentChange(BaseModel):
    level: Literal["public", "team", "management"]


class CandidateChange(BaseModel):
    status: Literal["new", "interview", "hired", "rejected"] | None = None
    name: str | None = Field(default=None, min_length=1, max_length=80)


class QuestionIn(BaseModel):
    question: str = Field(min_length=3, max_length=500)


async def body(request: Request, limit=documents.MAX_BYTES):
    """The file itself. Stops reading as soon as it is too large."""
    data = bytearray()
    async for part in request.stream():
        data += part
        if len(data) > limit:
            raise HTTPException(413, f"This file is larger than {limit // 1_000_000} MB.")
    return bytes(data)


def build(database, office):
    api = APIRouter()

    def shown(db, d):
        passages = db.scalar(select(func.count()).select_from(Passage).where(Passage.document_id == d.id))
        return {"id": d.id, "name": d.name, "kind": d.kind, "pages": d.pages, "level": d.level, "passages": passages, "created_at": d.created_at}

    def find(db, model, item_id):
        item = db.get(model, item_id)
        if item is None:
            raise HTTPException(404, "Not found.")
        return item

    @api.get("/documents")
    def list_documents(db=Depends(database)):
        return [shown(db, d) for d in db.scalars(select(Document).order_by(Document.id.desc()))]

    @api.post("/documents/upload", status_code=201)
    async def upload(request: Request, name: str = Query(min_length=3, max_length=200), level: Literal["public", "team", "management"] = "team", db=Depends(database)):
        data = await body(request)

        def save():
            try:
                document = documents.add(db, name, data, level)
            except documents.FileProblem as e:
                raise HTTPException(422, str(e))
            db.commit()
            return shown(db, document)

        return await run_in_threadpool(save)

    @api.get("/documents/{document_id}")
    def read_document(document_id: int, db=Depends(database)):
        d = find(db, Document, document_id)
        passages = db.scalars(select(Passage).where(Passage.document_id == d.id).order_by(Passage.id))
        return {**shown(db, d), "text": [{"mark": documents.mark(d, p.page), "text": p.text} for p in passages]}

    @api.patch("/documents/{document_id}")
    def change_document(document_id: int, data: DocumentChange, db=Depends(database)):
        d = find(db, Document, document_id)
        d.level = data.level
        db.commit()
        return shown(db, d)

    @api.delete("/documents/{document_id}", status_code=204)
    def delete_document(document_id: int, db=Depends(database)):
        d = find(db, Document, document_id)
        db.execute(delete(Passage).where(Passage.document_id == d.id))
        db.delete(d)
        db.commit()

    @api.post("/ask")
    def ask(data: QuestionIn, db=Depends(database), place=Depends(office)):
        try:
            return answers.answer(db, place.llm, data.question.strip(), documents.LEVELS["management"])
        except LLMError as e:
            raise HTTPException(502, f"The AI service did not give a usable answer: {e}")

    @api.get("/jobs")
    def list_jobs(db=Depends(database)):
        return [hiring.row(db, j) for j in db.scalars(select(Job).order_by(Job.status.desc(), Job.id.desc()))]

    def tidy(data):
        values = data.model_dump()
        for key in ("must", "nice"):
            values[key] = [v.strip()[:200] for v in values[key] if v.strip()]
        if not values["must"]:
            raise HTTPException(422, "Write at least one thing the job needs.")
        return values

    @api.post("/jobs", status_code=201)
    def add_job(data: hiring.JobIn, db=Depends(database)):
        job = Job(**tidy(data))
        db.add(job)
        db.commit()
        return hiring.row(db, job)

    @api.put("/jobs/{job_id}")
    def change_job(job_id: int, data: hiring.JobIn, db=Depends(database)):
        job, values = find(db, Job, job_id), tidy(data)
        if (job.must, job.nice) != (values["must"], values["nice"]):
            # Old marks belong to the old requirements.
            for c in db.scalars(select(Candidate).where(Candidate.job_id == job.id)):
                c.score, c.points = None, None
        for key, value in values.items():
            setattr(job, key, value)
        db.commit()
        return hiring.row(db, job)

    @api.delete("/jobs/{job_id}", status_code=204)
    def delete_job(job_id: int, db=Depends(database)):
        job = find(db, Job, job_id)
        db.execute(delete(Candidate).where(Candidate.job_id == job.id))
        db.delete(job)
        db.commit()

    @api.get("/jobs/{job_id}")
    def show_job(job_id: int, db=Depends(database)):
        job = find(db, Job, job_id)
        people = db.scalars(select(Candidate).where(Candidate.job_id == job.id).order_by(Candidate.score.desc().nulls_last(), Candidate.id)).all()
        return {**hiring.row(db, job), "people": [
            {"id": c.id, "name": c.name, "email": c.email, "phone": c.phone, "score": c.score, "points": c.points, "status": c.status, "warning": c.warning} for c in people
        ]}

    @api.post("/jobs/{job_id}/upload", status_code=201)
    async def upload_cv(job_id: int, request: Request, name: str = Query(min_length=3, max_length=200), db=Depends(database)):
        data = await body(request)

        def save():
            job = find(db, Job, job_id)
            try:
                text = "\n".join(documents.read_file(name, data))
            except documents.FileProblem as e:
                raise HTTPException(422, str(e))
            if len(text) > 60_000:
                raise HTTPException(422, "This is too long for a CV.")
            if any(c.text == text for c in db.scalars(select(Candidate).where(Candidate.job_id == job.id))):
                raise HTTPException(409, "This CV is already in the list.")
            c = hiring.add(db, job, text, name)
            db.commit()
            return {"id": c.id, "name": c.name, "warning": c.warning}

        return await run_in_threadpool(save)

    @api.post("/jobs/{job_id}/screen", status_code=201)
    def screen(job_id: int, db=Depends(database), place=Depends(office)):
        try:
            run = hiring.screen(db, find(db, Job, job_id), place.llm.demo)
        except ValueError as e:
            raise HTTPException(409, str(e))
        db.commit()
        place.worker.wake.set()
        return {"run_id": run.id}

    @api.get("/candidates/{candidate_id}")
    def show_candidate(candidate_id: int, db=Depends(database)):
        c = find(db, Candidate, candidate_id)
        return {"id": c.id, "name": c.name, "text": c.text, "shown": c.shown}

    @api.patch("/candidates/{candidate_id}")
    def change_candidate(candidate_id: int, data: CandidateChange, db=Depends(database)):
        c = find(db, Candidate, candidate_id)
        if data.status:
            c.status = data.status
        if data.name:
            c.name, c.shown = data.name.strip(), hiring.hide(c.text, data.name)
        db.commit()
        return {"id": c.id, "name": c.name, "status": c.status}

    @api.delete("/candidates/{candidate_id}", status_code=204)
    def delete_candidate(candidate_id: int, db=Depends(database)):
        db.delete(find(db, Candidate, candidate_id))
        db.commit()

    return api
