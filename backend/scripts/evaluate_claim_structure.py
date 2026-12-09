"""Offline replay of recorded and controlled responses; no generation or embedding calls."""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from app.schemas import AnalysisResult
from app.services.claim_grounding import validate_claim_response

ROOT = Path(__file__).resolve().parents[2]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path,required=True)
    args = parser.parse_args()
    if args.output.exists():
        raise SystemExit("Refusing to overwrite a recorded evaluation.")
    fixture = json.loads((ROOT / "backend/tests/fixtures/recorded_itsdangerous_claims.json").read_text(encoding="utf-8"))
    annotations = json.loads((ROOT / "docs/research/phase7/claim-support-examples.json").read_text(encoding="utf-8"))
    a = AnalysisResult.model_validate(fixture["analysis"])
    results = {}
    for name,response in (("recorded",fixture["response"]),("controlled",annotations["controlled_input"])):
        answer,refs,audit = validate_claim_response(response,a,fixture["references"])
        results[name] = {"rendered_answer":answer,"citations":refs,"structural_audit":audit}
    result = {"snapshot_id":a.id,"commit":a.commit_sha,"results":results,"external_requests":0,
              "warning":"Structural checks do not establish semantic entailment; human labels are separate."}
    args.output.parent.mkdir(parents=True,exist_ok=True)
    with args.output.open("x",encoding="utf-8") as stream:
        json.dump(result,stream,indent=2)
    print("Replayed recorded and controlled claims locally; no provider request.")


if __name__ == "__main__":
    main()
