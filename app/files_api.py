"""Routes for documents and questions about them. main.py adds them behind the owner's login."""

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select

from app import answers, documents
from app.db import Document, Passage
from app.llm import LLMError


class DocumentChange(BaseModel):
    level: Literal["public", "team", "management"]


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

    return api
