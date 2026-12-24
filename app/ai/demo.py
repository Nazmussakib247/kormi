"""Canned answers for trying the app without an API key. No AI is involved."""

import json
import re
import time

from app.office.answers import Answer, SearchWords
from app.office.calls import CallReply
from app.office.documents import MARK, related, tokens
from app.office.hiring import PHONE, Point
from app.team.engine import Action, Plan, PlannedTask, Report, Review, ReviewStep, Work, WorkStep
from app.team.picture import Picture


FILLER = {"experience", "knowledge", "knows", "know", "built", "such", "year", "years", "good", "database"}


class DemoLLM:
    demo = True

    def __init__(self, delay=2.5):
        self.delay = delay

    def ask(self, role, system, prompt, shape, check=None):
        time.sleep(self.delay)
        agent = re.search(r"You are the (.+?) agent\.", system)
        name = agent.group(1) if agent else "CEO"
        if shape is SearchWords:
            return SearchWords(queries=[re.search(r"The question: (.*)", prompt).group(1)[:200]])
        if shape is CallReply:
            return self.talk(prompt)
        if shape is Answer:
            return self.quote(prompt)
        if shape is Plan:
            return self.plan(prompt)
        if shape is ReviewStep:
            if "| **Total** |" in prompt and "steps so far" not in prompt:
                return ReviewStep(why="Check the total myself.", tool="calculator", arguments={"expression": "300 + 600 + 200"})
            return ReviewStep(final=self.review(system, prompt))
        if shape is Report:
            return Report(report=(
                "## Result\nThe team finished the demo tasks. The post, the lead scores, the emails and the budget are ready to read.\n\n"
                "## Next steps\n1. Add your company facts, so the text is about your real services.\n"
                "2. Add an API key to replace these canned answers with real work.\n\n"
                "*This is a demo run. Every text in it is a fixed example.*"
            ))
        return self.next_step(name, prompt)

    def quote(self, prompt):
        """No AI is involved, so the demo shows the sentence that shares most words with the question."""
        passages, question = prompt.removeprefix("Passages:\n").rsplit("\n\nThe question: ", 1)
        best, mark, asked = (0, "", ""), "", set(tokens(question))
        for line in passages.split("\n"):
            if MARK.fullmatch(line):
                mark = line
                continue
            for sentence in re.split(r"(?<=[.!?।])\s+", line):
                shared = sum(max((related(a, w) for w in set(tokens(sentence))), default=0) for a in asked)
                best = max(best, (shared, sentence, mark), key=lambda b: b[0])
        if best[0] < 0.4 * len(asked):
            return Answer(found=False, answer="The documents say nothing about this.")
        return Answer(found=True, answer=f"{best[1]} {best[2]}")

    def talk(self, prompt):
        """Reads the sentence that fits best out of the facts and documents."""
        known, _, talk = prompt.partition("\n\nThe call so far:\n")
        said = re.findall(r"^Caller: (.*)$", talk, re.M)
        everything = " ".join(said)
        name = re.search(r"(?:my name is|i am|this is|আমার নাম)\s+([^\W\d_]+)", everything, re.I)
        phone, bangla = PHONE.search(everything), bool(re.search("[\u0980-\u09ff]", said[-1]))
        lines = "\n".join(re.sub(r"^(Services|Facts): ", "", l) for l in known.split("\n") if not l.startswith(("Company:", "From the document")))
        found = self.quote(f"Passages:\n[Facts, part 1]\n{lines}\n\nThe question: {said[-1]}")
        over = bool(re.search(r"\b(bye|goodbye|thank you|thanks|no more)\b|ধন্যবাদ", said[-1], re.I))
        if over:
            reply = "ধন্যবাদ। আমাদের টিম আপনার সঙ্গে যোগাযোগ করবে।" if bangla else "Thank you for calling. The team has your message. Goodbye."
        elif found.found:
            reply = MARK.sub("", found.answer).strip()
        elif phone:
            reply = "নম্বরটা লিখে রেখেছি। আর কিছু জানার আছে?" if bangla else "I have written down your number. Is there anything else?"
        else:
            reply = "এটা আমার জানা নেই। আপনার নাম আর ফোন নম্বর বলুন, টিম আপনাকে জানাবে।" if bangla else "I do not know that. Tell me your name and phone number, and the team will answer you."
        return CallReply(reply=reply, person=name.group(1).title() if name else "", phone=phone.group().strip() if phone else "", summary=f"The caller said: {said[0][:300]}", finished=over)

    def next_step(self, name, prompt):
        done = prompt.count("\nResult: ")
        if name in ("Lead generation", "Sales executive") and done == 0:
            return WorkStep(why="See who is in the list.", tool="list_leads", arguments={"query": "", "page": 1})
        if name == "Call center agent" and done == 0:
            return WorkStep(why="Read the question.", tool="read_records", arguments={"table": "tickets", "query": "open"})
        if name == "Recruiter":
            ids = re.search(r"each of these candidates: ([\d, ]+)", prompt)
            ids = [int(i) for i in ids.group(1).split(",")] if ids else []
            if done < len(ids):
                return WorkStep(why="Read the next CV.", tool="read_cv", arguments={"id": ids[done], "part": 1})
        if name == "Accountant" and done == 0:
            return WorkStep(why="Add up the cost.", tool="calculator", arguments={"expression": "3*100 + 6*100 + 2*100"})
        if name == "Sales executive" and done == 1 and "sent back with this feedback" in prompt:
            return WorkStep(why="Keep this lesson.", tool="remember",
                            arguments={"text": "Start every first email with something from that lead's own record."})
        return WorkStep(final=self.work(name, prompt))

    def leads(self, prompt):
        found = re.search(r'^Result: (\{"leads".*\})$', prompt, re.M)
        return json.loads(found.group(1))["leads"] if found else []

    def plan(self, prompt):
        tasks = [
            PlannedTask(agent="content_writer", title="Write a post about slow, outdated websites",
                        brief="One LinkedIn post for small business owners that explains the problem and invites them to a free site check."),
            PlannedTask(agent="lead_generator", title="Score the leads in the list",
                        brief="Give every lead a fit score from 0 to 100 with a reason taken from its record."),
            PlannedTask(agent="accountant", title="Budget for one website project",
                        brief="Cost table for a five page website, with totals and assumptions."),
        ]
        if "Leads in the list: 0" not in prompt:
            tasks.insert(2, PlannedTask(agent="sales_executive", title="First email to the best leads", depends_on=[2],
                                        brief="A short, personal email to each lead that scored well and has an email address."))
        if re.search(r"In the records: [1-9]\d* open ticket", prompt):
            tasks.append(PlannedTask(agent="call_center_agent", title="Answer the open ticket", brief="Read the oldest open ticket and write a kind reply that promises nothing."))
        return Plan(summary="Marketing brings attention, lead generation finds who fits, sales writes to them, "
                            "and finance prepares the numbers for a first offer.", tasks=tasks)

    def work(self, name, prompt):
        again = "sent back with this feedback" in prompt
        if name == "Content writer":
            ending = ("\n\nSend us your website address and we will reply with the three things to fix first."
                      if again else "\n\nContact us to learn more about our services.")
            return Work(summary="Second version, with one clear next step for the reader." if again else "LinkedIn post about slow websites.",
                        document="A customer opens your website on a phone. It takes nine seconds to load. "
                                 "They close it and call the next shop.\n\nMost owners never see this happen, because nobody calls to complain." + ending,
                        assumptions=["The load time is an example, not a measurement."],
                        actions=[Action(type="publish_post", body="A customer opens your website on a phone. It takes nine seconds. They call the next shop." + ending,
                                        picture=Picture(headline="Nine seconds is too long.", line="A quick website keeps your customers", button="Ask us how", style="night"))])
        if name == "Call center agent":
            found = re.search(r'^Result: (\{"tickets".*\})$', prompt, re.M)
            tickets = json.loads(found.group(1))["tickets"] if found else []
            t = tickets[-1] if tickets else None
            return Work(summary="One reply to the oldest ticket.", document="One reply to the oldest open ticket.", actions=[] if t is None else [
                Action(type="reply_ticket", ticket_id=t["id"], body=f"Hello {t['person']},\n\nI am sorry about this. A technician looks at it today. Which button did you press just before the error?")])
        if name == "Recruiter":
            return self.compare(prompt)
        if name == "Lead generation":
            leads = self.leads(prompt)
            scored = [(l, min(95, 35 + min(len(l["notes"]), 80) // 2 + (20 if l["has_email"] else 0))) for l in leads]
            rows = "\n".join(f"| {l['company'] or l['person']} | {s} |" for l, s in scored) or "| No leads yet | 0 |"
            return Work(summary=f"Scored {len(leads)} leads.",
                        document=f"| Lead | Score |\n|---|---|\n{rows}\n\nLook next for shops and clinics that take bookings by phone.",
                        actions=[Action(type="score_lead", lead_id=l["id"], score=s,
                                        reason="Has notes and an email address." if l["has_email"] else "No email address in the record.")
                                 for l, s in scored])
        if name == "Sales executive":
            chosen = [l for l in self.leads(prompt) if l["can_email"]][:3]
            actions = []
            for l in chosen:
                opening = (f"This is what we noted about {l['company'] or 'your business'}: {l['notes'][:120].rstrip('.').lower()}."
                           if again and l["notes"] else "We help businesses grow with modern software.")
                actions.append(Action(type="send_email", lead_id=l["id"], subject=f"A question about {l['company'] or 'your website'}",
                                      body=f"Hello {l['person'] or 'there'},\n\n{opening}\n\nWould a 15 minute call this week be useful?"))
            return Work(summary="Each email now starts from the lead's own situation." if again else f"Drafted {len(actions)} first emails.",
                        document="One short email for each lead we may write to. The texts are listed under Emails.", actions=actions)
        return Work(summary="Budget table for a five page website.",
                    document="| Item | Days | Cost |\n|---|---|---|\n| Design | 3 | 300 |\n| Build | 6 | 600 |\n| Testing | 2 | 200 |\n| **Total** | **11** | **1100** |",
                    assumptions=["One day of work costs 100. Replace this with your own rate."])

    def compare(self, prompt):
        """Looks for the words of each requirement in the CV. A real model understands them."""
        wanted = re.findall(r"^(\d+)\. (.+) \((?:must|nice to have)\)$", prompt, re.M)
        actions, lines = [], []
        for number, text in re.findall(r"Result: Candidate (\d+), part 1[^\n]*\n(.*?)(?=\n\d+\. read_cv|\n\nYou may use|\n\nFinish now|\Z)", prompt, re.S):
            points = []
            for n, need in wanted:
                asked = set(tokens(need)) - FILLER or set(tokens(need))
                best = max(((sum(max((related(a, w) for w in tokens(line)), default=0) for a in asked), line.strip()) for line in text.split("\n") if line.strip()), default=(0, ""))
                share = best[0] / max(1, len(asked))
                met = "yes" if share >= 0.7 else "partly" if share >= 0.3 else "no"
                points.append(Point(number=int(n), met=met, quote="" if met == "no" else best[1][:300]))
            actions.append(Action(type="score_candidate", candidate_id=int(number), points=points))
            lines.append(f"**Candidate {number}** shows {sum(p.met == 'yes' for p in points)} of {len(points)} requirements clearly. "
                         "Ask about: " + (", ".join(need for (_, need), p in zip(wanted, points) if p.met != "yes") or "nothing, everything is there") + ".")
        return Work(summary=f"Compared {len(actions)} CVs with the requirements.", document="\n\n".join(lines) or "There was no CV to read.", actions=actions)

    def review(self, system, prompt):
        if "We help businesses grow with modern software" in prompt:
            return Review(approved=False, score=4, feedback="The opening line could go to anyone. Start each email with something from that lead's own record.")
        if "Contact us to learn more" in prompt:
            return Review(approved=False, score=5, feedback="The ending is vague. Tell the reader one exact thing to do and what they get for it.")
        if "Accountant agent" in system.split("reviewing", 1)[-1]:
            return Review(approved=True, score=8, feedback="The totals add up and the day rate is marked as an assumption.")
        if "Lead generation agent" in system.split("reviewing", 1)[-1]:
            return Review(approved=True, score=8, feedback="Each score points to something in the record.")
        return Review(approved=True, score=9, feedback="The feedback is dealt with. Ready to use.")
