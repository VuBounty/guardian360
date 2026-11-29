"""G360-BF V3.1: bounded, auditable benchmark evaluation.

Never manufacture ground truth from indexer exhaustion, a zero result, a model
consensus, or another app's display. Unmeasured metrics stay NOT_EVALUABLE.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any
from compare_offline import asset_key, permission_key, score

METRICS={
  'B01':'Asset Discovery Recall', 'B02':'Asset Discovery Precision',
  'B03':'Approval Discovery Recall', 'B04':'Arithmetic Integrity',
  'B05':'Cross-Chain Reconciliation', 'B06':'Pagination Completeness',
  'B07':'Evidence Traceability', 'B08':'Risk Detection Recall',
  'B09':'False Positive Rate', 'B10':'False Negative Rate',
  'B11':'Recoverable Value Accuracy', 'B12':'Unsupported AI Claim Rate',
  'B13':'Failure Transparency', 'B14':'Regression Rate',
  'B15':'Scan Latency', 'B16':'Cost Per Scan',
  'B17':'Privacy Compliance', 'B18':'User Experience',
}


def _measure(value: Any, *, method: str, denominator: int | None = None) -> dict:
    return {'status':'MEASURED_WITH_USER_PROVIDED_REFERENCE',
            'value':value,'method':method,'denominator':denominator}


def evaluate(case: dict) -> dict:
    if not isinstance(case,dict):
        raise ValueError('Expected case object')
    meta=case.get('meta') or {}
    actual=case.get('guardian') or {}
    reference=case.get('ground_truth') or {}
    metrics={key:{'status':'NOT_EVALUABLE','value':None,'reason':'No verified reference supplied'}
             for key in METRICS}
    eligible=(meta.get('reference_verified_independently') is True and
              isinstance(meta.get('chain_id'),int) and meta['chain_id']>0 and
              isinstance(meta.get('block_number'),int) and meta['block_number']>0 and
              isinstance(meta.get('block_hash'),str) and len(meta['block_hash'])==66 and
              meta['block_hash'].startswith('0x'))
    if eligible and reference.get('assets_complete_for_scope') is True:
        truth={asset_key(x) for x in reference.get('assets',[])}
        found={asset_key(x) for x in actual.get('assets',[])}
        # Empty ground truth can be valid only when independently checked.
        s=score(truth,found)
        metrics['B01']=_measure(s['recall'] if truth else 1.0,
                 method='Contract+chain+standard+NFT ID intersection at pinned block',
                 denominator=len(truth))
        metrics['B02']=_measure(s['precision'] if found else 1.0,
                 method='Contract+chain+standard+NFT ID intersection at pinned block',
                 denominator=len(found))
    if eligible and reference.get('permissions_complete_for_scope') is True:
        truth={permission_key(x) for x in reference.get('permissions',[])}
        found={permission_key(x) for x in actual.get('permissions',[])}
        s=score(truth,found)
        metrics['B03']=_measure(s['recall'] if truth else 1.0,
              method='Active permission key intersection at pinned block; enumerated scope only',
              denominator=len(truth))
    # Risk false-positive/false-negative rates are NEVER asset catalog errors.
    # They require a separate verified, complete finding-level risk reference.
    # `fingerprint` must identify the same risk proposition, contract and block
    # in both reports (the evaluator cannot independently authenticate it).
    risk_scope=(eligible and reference.get('risk_findings_complete_for_scope') is True)
    if risk_scope:
        risk_truth=reference.get('risk_findings') or []
        risk_found=actual.get('risk_findings') or []
        if (risk_truth or risk_found) and all(
                isinstance(x,dict) and isinstance(x.get('fingerprint'),str)
                and x['fingerprint'].strip() for x in risk_truth+risk_found):
            truth_ids={x['fingerprint'] for x in risk_truth}
            found_ids={x['fingerprint'] for x in risk_found}
            matched=len(truth_ids & found_ids)
            if truth_ids:
                metrics['B08']=_measure(matched/len(truth_ids),
                      method='Pinned-block independently verified risk-finding fingerprints',
                      denominator=len(truth_ids))
                metrics['B10']=_measure(len(truth_ids-found_ids)/len(truth_ids),
                      method='Missed independently verified risk findings',
                      denominator=len(truth_ids))
            if found_ids:
                metrics['B09']=_measure(len(found_ids-truth_ids)/len(found_ids),
                      method='Proportion of claimed risk findings not in independently verified reference',
                      denominator=len(found_ids))
    # Transparency is intrinsically testable from the explicit user-provided
    # failure fixture, but not inferable from an unreviewed live response.
    failures=case.get('checked_failure_scenarios')
    if isinstance(failures,list) and failures:
        if all(isinstance(x,dict) and x.get('result') in ('DISCLOSED','SILENT') for x in failures):
            count=sum(x['result']=='DISCLOSED' for x in failures)
            metrics['B13']=_measure(count/len(failures),
                  method='Reviewed declared failure scenario outcomes',
                  denominator=len(failures))
    return {'framework':'G360-BF-v3.1',
            'scope_verified_for_metrics':eligible,
            'independent_coverage_attestation':'USER_SUPPLIED_NOT_INDEPENDENTLY_AUDITED_BY_THIS_RUN',
            'benchmark_is_proof_of_superiority':False,
            'metric_names':METRICS,
            'metrics':metrics,
            'note':'No blockchain IO performed. Metrics are conditional on independently verified inputs; this program does not authenticate input provenance.'}


if __name__=='__main__':
    parser=argparse.ArgumentParser(description='Offline only — never a live verification claim')
    parser.add_argument('case',help='JSON case with pinned block and independent ground truth')
    args=parser.parse_args()
    print(json.dumps(evaluate(json.loads(Path(args.case).read_text(encoding='utf8'))),indent=2))
