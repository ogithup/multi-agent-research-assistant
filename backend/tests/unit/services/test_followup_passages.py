from app.services.followup_service import _report_passages

# Writer output: no blank line between a heading and its content.
REPORT = """# Soru
## Özet
PostgreSQL MVCC kullanır [1].
## Bulgular
- Citus 12 schema-based sharding sunar. [2]
- MongoDB replica set ile failover sağlar. [3]
## Kaynakça
[1] a — https://a.example
"""


def test_passages_survive_headings_without_blank_lines() -> None:
    passages = _report_passages(REPORT, "Citus sharding nasıl çalışır?")

    assert [p.n for p in passages] == [2, 1, 3]
    assert passages[0].text == "- Citus 12 schema-based sharding sunar. [2]"
