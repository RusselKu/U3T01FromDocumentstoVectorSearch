from pathlib import Path


def test_all_requirements_are_pinned():
    req_file = Path(__file__).resolve().parent.parent / "requirements.txt"
    lines = [
        line.strip()
        for line in req_file.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]
    assert len(lines) > 0
    for line in lines:
        assert "==" in line, f"Unpinned dependency found in requirements.txt: {line}"
        assert ">=" not in line and "<=" not in line and "~=" not in line, (
            f"Range specifier not allowed in pinned requirements.txt: {line}"
        )
