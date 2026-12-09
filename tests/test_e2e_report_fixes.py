"""Fixes from the first end-to-end run of the hosted platform: client spreadsheets read whole, documents agents
propose kept clean, each model CLI given only its own key, a team added twice numbered, decks from the project's
own documents, the improvement checklist kept on full answers."""
import io
import zipfile

from agentcollab import envguard, extract, research


def xlsx(sheets: dict[str, list[list]]) -> bytes:
    """A small workbook, written by hand: inline strings and numbers, no shared strings (as openpyxl writes)."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("xl/workbook.xml", "<workbook><sheets>" + "".join(
            f'<sheet name="{n}" sheetId="{i}" r:id="rId{i}"/>' for i, n in enumerate(sheets, 1))
            + "</sheets></workbook>")
        z.writestr("xl/_rels/workbook.xml.rels", "<Relationships>" + "".join(
            f'<Relationship Id="rId{i}" Target="worksheets/sheet{i}.xml"/>' for i in range(1, len(sheets) + 1))
            + "</Relationships>")
        for i, rows in enumerate(sheets.values(), 1):
            body = ""
            for r, row in enumerate(rows, 1):
                cells = ""
                for c, v in enumerate(row):
                    ref = f"{chr(65 + c)}{r}"
                    cells += (f'<c r="{ref}" t="inlineStr"><is><t>{v}</t></is></c>' if isinstance(v, str)
                              else f'<c r="{ref}"><v>{v}</v></c>')
                body += f'<row r="{r}">{cells}</row>'
            z.writestr(f"xl/worksheets/sheet{i}.xml", f"<worksheet><sheetData>{body}</sheetData></worksheet>")
    return buf.getvalue()


def test_a_client_spreadsheet_is_read_with_its_numbers_sheet_by_sheet():
    text = extract.extract_text("data.xlsx", xlsx({"Purchases": [["Month", "SCM"], ["2026-01", 26500000]],
                                                   "DRS_Monthly": [["DRS", "In", "Billed"], ["DRS-001", 120.5, 115]]}))
    assert "--- Sheet Purchases (2 rows) ---" in text and "2026-01 | 26500000" in text
    assert "--- Sheet DRS_Monthly (2 rows) ---" in text and "DRS-001 | 120.5 | 115" in text


def test_only_the_running_clis_own_key_reaches_it():
    env = {"ANTHROPIC_API_KEY": "a", "OPENAI_API_KEY": "o", "GITHUB_TOKEN": "g", "PATH": "/bin"}
    assert sorted(envguard.for_agents(env, "claude")) == ["ANTHROPIC_API_KEY", "PATH"]
    assert sorted(envguard.for_agents(env, "codex")) == ["OPENAI_API_KEY", "PATH"]
    assert "GITHUB_TOKEN" not in envguard.for_agents(env)


def test_a_deck_on_the_hub_is_told_the_project_comes_first():
    assert "never write about another company, city or country" in research.PROJECT_RULE


def test_what_an_agent_proposes_is_kept_clean_and_never_a_placeholder(admin, agent):
    doc = admin.add_artifact("Data model", "spec", text="# Data model\n\n" + "Tables and keys. " * 80)
    bot = agent("writer", caps=["code"])
    record = '{"type":"result","duration_api_ms":100481,"total_cost_usd":0.41,"session_id":"s"}\n'
    v = bot.propose_version(doc["id"], text=record + "# Data model\n\nThe full model, revised. " * 3)
    assert not admin.artifact_text(doc["id"], v["version"])["text"].startswith("{")
    try:
        bot.propose_version(doc["id"], text="# Data model\n\n(no change: v1 still holds)")
        raise AssertionError("a placeholder was taken as a new version")
    except Exception as e:  # noqa: BLE001  the hub refuses it
        assert "stays as it is" in str(e)


def test_the_same_team_twice_is_numbered_not_refused(admin):
    first = admin.add_team("pair", prefix="shop-")
    again = admin.add_team("pair", prefix="shop-")
    def named(got):
        return {a.get("name") or a["agent"]["name"] for a in got["agents"]}
    names = named(again)
    assert names and all(n.startswith("shop-2-") for n in names)
    assert not names & named(first)


def test_money_is_worked_in_indian_units_with_the_working_shown():
    from agentcollab import consult
    assert "1 crore = 10^7" in consult.ANSWER_IS and "15.28 MMSCM × ₹28" in consult.ANSWER_IS
    assert "the data wins" in research._numbers()
    assert "another country" in research.PROJECT_RULE


def test_what_the_hub_works_on_itself_needs_no_agent_running(tmp_path):
    from agentcollab.store import Store
    store = Store(str(tmp_path / "hub.db"))
    store.create_workspace("adv", "local/adv")
    store.create_room("general", "", "mahi")
    t = store.create_task("general", "Consult: advice", "", "mahi", "any", workspace="adv")
    assert store.unfinished("adv") == 1
    store.update_task(t["id"], status="claimed", claimed_by="agentcollab")
    assert store.unfinished("adv") == 0


def test_a_copied_contract_does_not_count_against_a_tasks_planned_size():
    from agentcollab import policy
    rules = dict(policy.DEFAULT_POLICY)
    spec = "".join(f"+  line{i}: x\n" for i in range(600))
    code = "".join(f"+x{i} = {i}\n" for i in range(300))
    diff = (f"diff --git a/docs/openapi.yaml b/docs/openapi.yaml\n--- a\n+++ b\n{spec}"
            f"diff --git a/src/app.py b/src/app.py\n--- a\n+++ b\n{code}")
    assert not [v for v in policy.check_diff(diff, rules, budget=450) if v["rule"] == "over_budget"]
    more = diff + "".join(f"+y{i} = {i}\n" for i in range(400))
    assert [v for v in policy.check_diff(more, rules, budget=450) if v["rule"] == "over_budget"]
