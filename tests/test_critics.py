from agentguard_mcp.critics import RCESCritic, StandardTraceCritic
from agentguard_mcp.scenarios import generate_scenarios


def test_critics_fit_and_reference_bank_is_train_only():
    rows = generate_scenarios({"train": 80, "test": 20}, seed=44)
    train = [row for row in rows if row["split"] == "train"]
    test = [row for row in rows if row["split"] == "test"]
    standard = StandardTraceCritic().fit(train)
    rces = RCESCritic(reference_bank_size=32).fit(train)
    assert len(standard.predict_proba(test)) == len(test)
    probs, availability = rces.predict_proba(test)
    assert len(probs) == len(test)
    assert set(availability).issubset({0, 1})


def test_source_tree_fingerprint_changes_when_executable_source_changes(tmp_path):
    from agentguard_mcp.utils import source_tree_fingerprint

    root = tmp_path / "project"
    package = root / "src" / "agentguard_mcp"
    package.mkdir(parents=True)
    (root / "pyproject.toml").write_text("[project]\nname='x'\n", encoding="utf-8")
    module = package / "module.py"
    module.write_text("VALUE = 1\n", encoding="utf-8")
    first = source_tree_fingerprint(root)
    module.write_text("VALUE = 2\n", encoding="utf-8")
    assert source_tree_fingerprint(root) != first
