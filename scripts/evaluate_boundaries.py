"""使用本地模型检查两类已知误判；不读写数据库。命中率仅针对这些检查项。"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from summarize import summarize


def check_result(result, check):
    value = result
    for part in check['field'].split('.'):
        value = value.get(part) if isinstance(value, dict) else None
    if 'equals' in check:
        return value == check['equals']
    if not isinstance(value, list):
        return False
    if 'empty' in check:
        return not value
    if 'count' in check:
        return len(value) == check['count']
    expected = check.get('has', check.get('lacks'))
    matches = any(isinstance(item, dict) and all(item.get(k) == v for k, v in expected.items()) for item in value)
    return matches if 'has' in check else not matches


def main():
    from dotenv import load_dotenv
    load_dotenv(ROOT / '.env')
    cases = json.loads((ROOT / 'tests/fixtures/summary_boundaries.json').read_text())
    total = passed = 0
    for case in cases:
        result = summarize(case['timeline'], msg_type='conversation', speaker_sources=case['channels'])
        failures = [check for check in case['checks'] if not check_result(result, check)]
        total += len(case['checks'])
        passed += len(case['checks']) - len(failures)
        print(json.dumps({'case': case['name'], 'checks': len(case['checks']),
                          'failed_checks': failures, 'result': result}, ensure_ascii=False), flush=True)
    print(json.dumps({'passed_checks': passed, 'total_checks': total,
                      'note': '仅为已知边界检查，不是整体标签精确率或召回率'}, ensure_ascii=False))
    return 0 if passed == total else 1


if __name__ == '__main__':
    sys.exit(main())
