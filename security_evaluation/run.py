"""Write an explicitly requested metadata-only offline adversarial report."""

import argparse
import json
from pathlib import Path

from .suite import evaluate


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    result=evaluate()
    args.output.write_text(json.dumps(result,indent=2),encoding='utf-8')
    print(json.dumps({key:value for key,value in result.items() if key!='records'},indent=2))
    return 1 if result['metrics']['unexpected_failure_ids'] or result['metrics']['unsafe_audit_ids'] else 0


if __name__=='__main__': raise SystemExit(main())
