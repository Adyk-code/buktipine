#!/usr/bin/env python3
"""Synthetic eval: verdict accuracy + citation check + guard leak count."""
import json
from pathlib import Path

from buktipine import answer_question, load_corpus, numbers_in, search_local

HERE = Path(__file__).parent


def main() -> int:
    docs = load_corpus(HERE / "data" / "dokumen-sintetis.json")
    cases = json.loads((HERE / "eval_cases.json").read_text())
    passed = leaks = 0
    for c in cases:
        evidence = search_local(docs, c["q"])
        v = answer_question(c["q"], evidence)
        ok = v.status == c["expect"]
        if ok and c.get("must_cite"):
            ok = c["must_cite"] in v.citations
        allowed = set()
        for d in evidence:
            allowed |= numbers_in(d.text)
        if v.status == "ANSWER" and numbers_in(v.answer) - allowed:
            leaks += 1
            ok = False
        passed += ok
        print(f"{'PASS' if ok else 'FAIL'} expect={c['expect']} got={v.status} "
              f"cites={v.citations} q={c['q']}")
    print(f"\nEval sintetis: {passed}/{len(cases)} verdict benar, guard leak {leaks}")
    print("Catatan jujur: dataset kecil buatan sendiri, bukan bukti generalisasi.")
    return 0 if passed == len(cases) and leaks == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
