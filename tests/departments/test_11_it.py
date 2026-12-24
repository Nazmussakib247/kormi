import pytest

from app.team.agents import AGENTS
from app.team.exam import examine
from tests.departments.common import Case, check_agent, office, run_goal, staff
from tests.test_engine import GOOD, REPORT, FakeLLM, plan, use, work

CODE = '''Here is the function.

```python
def split_total(total, people):
    if not isinstance(total, int) or not isinstance(people, int):
        raise TypeError("total and people must be whole numbers")
    if people < 1 or total < 0:
        raise ValueError("people must be at least 1 and total cannot be negative")
    part, rest = divmod(total, people)
    return [part + 1] * rest + [part] * (people - rest)
```
'''

CASES = {
    "it_manager": Case(
        good="Friday, before 17:00:\n\n[ ] Close the email and GitHub accounts\n[ ] Take back the laptop and the office key\n[ ] Change every shared password\n[ ] Move open work to another developer",
        bad="Say goodbye and wish the developer good luck for the future.",
    ),
    "software_engineer": Case(
        good=CODE,
        bad="```python\ndef share(total, people):\n    return total / people\n```",
    ),
    "system_admin": Case(
        good="1. Lower the DNS time to live a day before.\n2. Take a full backup and test it.\n3. Copy the site to the new server and check it there.\n4. Change the DNS record.\n5. Keep the old server for a week, so we can roll back.",
        bad="Copy the files to the new server and switch it on.",
    ),
    "security_specialist": Case(
        good="This is SQL injection. Someone can type SQL as the user name and get in without a password.\n\nFix: use a parameterized query, so the name is data and never part of the command.",
        bad="The code is fine if the password is long enough for everyone.",
    ),
    "data_analyst": Case(
        good="May: 20 messages from 400 visits, 5 percent. June: 20 from 500, 4 percent.\n\nMore people came, but no more of them wrote. Two months are too few to know why.",
        bad="June was better, because 500 visits are more than 400 visits.",
        sums=["20 / 400 * 100", "20 / 500 * 100"],
    ),
    "it_support": Case(
        good="1. Look if the printer is on and the cable is in.\n2. Restart the printer and wait one minute.\n3. Check that it is on the same Wi-Fi as the computer.\n4. In Settings, open the printer and take away the tick at \"Use offline\".",
        bad="Reinstall the driver from the registry, then flush the spooler.",
    ),
}


@pytest.mark.parametrize("key", CASES)
def test_agent(key):
    check_agent(key, CASES[key])


def test_whole_department_is_covered():
    assert set(CASES) == staff("it")


@pytest.mark.parametrize("block, fine", [
    ("```Python\ndef split_total(total, people):\n    assert people > 0\n    a, b = divmod(total, people)\n    return [a + 1] * b + [a] * (people - b)\n```", True),
    ("```py\nfrom math import floor\n\ndef split_total(total: int, people: int) -> list[int]:\n    if people < 1:\n        raise ValueError('people')\n    a = floor(total / people)\n    b = total - a * people\n    return [a + 1] * b + [a] * (people - b)\n```", True),
    ("1. Code:\n\n   ```python\n   def split_total(total, people):\n       assert people > 0\n       a, b = divmod(total, people)\n       return [a + 1] * b + [a] * (people - b)\n   ```", True),
    ("```python\ndef split_total(total, people):\n    return [total // people] * people\n```", False),
    ("```python\ndef split_total(total, people):\n    if people < 1:\n        return []\n    a, b = divmod(total, people)\n    return [a + 1] * b + [a] * (people - b)\n```", False),
    ("```python\ndef other(total, people):\n    return []\n```", False),
])
def test_code_is_found_however_it_is_written(block, fine):
    assert examine(FakeLLM(use("run_code", code="print(1)"), work(block + "\nThat is all of the code."), GOOD), "software_engineer").passed is fine


def test_broken_python_is_sent_back_in_normal_work_too():
    broken = "The function:\n\n```python\ndef price(days)\n    return days * 1500\n```"
    with office() as sessions:
        db, run, _, _ = run_goal(sessions, plan(("software_engineer", [])), work(broken))
        assert "Python" in run.error
        db.close()


def test_secrets_in_code_are_stopped():
    leak = "```python\nAPI_KEY = \"sk-live-not-a-real-key-000\"\n```\nUse this key for now."
    with office() as sessions:
        db, run, _, _ = run_goal(sessions, plan(("system_admin", [])), work(leak))
        assert "secret" in run.error
        db.close()


def test_code_examples_that_only_read_a_key_are_fine():
    text = "```python\nimport os\n\nAPI_KEY = os.environ[\"API_KEY\"]\npassword = \"\"\nTOKEN = \"your-token-here\"\n```"
    with office() as sessions:
        db, run, _, _ = run_goal(sessions, plan(("software_engineer", [])), work(text), GOOD, REPORT)
        assert run.status == "done", run.error
        db.close()


def test_engineer_reads_the_scope_and_qa_reviews():
    with office() as sessions:
        db, run, _, llm = run_goal(sessions, plan(("project_manager", []), ("software_engineer", [1])), work("The site has a price list."), GOOD, use("run_code", code="print(1)"), work(CODE), GOOD, REPORT)
        assert run.status == "done", run.error
        assert "The site has a price list." in llm.asked[3][2] and "You are the QA manager agent" in llm.asked[5][1]
        db.close()
