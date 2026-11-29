"""Guardian 360 V3.1 P0 deterministic evidence / decision-safety projection.

This layer does not use any AI model, network, wallet connection, or keys.  It
must NEVER elevate indexer observations to verified balances, characterize a
contract as safe, or invent a liquid/recoverable valuation.  Use as a sidecar;
existing reports and raw provenance remain unchanged.
"""
from __future__ import annotations

from typing import Any
from decimal import Decimal, InvalidOperation


SCHEMA = 'guardian360.evidence.v3.1.p0-candidate'


def _sources(value: Any) -> list[str]:
    rows = value if isinstance(value, list) else [value]
    return sorted({str(v)[:80] for v in rows if isinstance(v, str) and v.strip()})


def _positive_valuation(asset: dict) -> str | None:
    """Never treat an absent, invalid or negative USD value as a financial fact."""
    if asset.get('verification') != 'VERIFIED' or asset.get('value_usd') is None:
        return None
    try:
        amount = Decimal(str(asset['value_usd']))
        if not amount.is_finite() or amount < 0:
            return None
    except (InvalidOperation, TypeError, ValueError):
        return None
    return format(amount, 'f')


def build_assessment(scan: dict) -> dict:
    register = (scan.get('asset_register') or {}).get('assets') or []
    chains = scan.get('chains') or []
    by_chain = {str(row.get('chain')): row for row in chains if isinstance(row, dict)}
    assessments = []
    review_count = 0
    unpriced_count = 0
    verified_count = 0
    for asset in register:
        if not isinstance(asset, dict):
            continue
        network = str(asset.get('chain') or '')
        c = by_chain.get(network) or {}
        coverage = c.get('coverage') or {}
        src_status = str(coverage.get('inventory_status') or 'SOURCE_STATUS_UNKNOWN')
        source = _sources(asset.get('source'))
        verified = (asset.get('verification') == 'VERIFIED' and
                    isinstance(c.get('block'), int) and c['block'] >= 0)
        conflict = bool(asset.get('provider_balance_conflict'))
        reasons = list(asset.get('reasons') or [])
        category = str(asset.get('category') or '')
        review = bool(reasons or category in ('suspected_spam', 'review')) or conflict
        # Quote presence, contract listing and native balance are distinct facts.
        quoted = _positive_valuation(asset) if verified else None
        risk = ('REVIEW_SIGNAL_NOT_A_FRAUD_VERDICT' if review else
                'NOT_ASSESSED_NOT_SAFE_CLEARANCE')
        value_note = ('Partial quoted USD; not executable proceeds or recoverable value.'
                      if quoted is not None else
                      'No verified USD valuation for this record; unpriced is not zero.')
        limitations = ['Blockchain-wide discovery completeness cannot be established.',
                       'Ownership, issuer authenticity, sellability and recoverable value are not proved.']
        if not verified:
            limitations.append('Asset balance has not been independently checked at a known block.')
        if src_status != 'SOURCE_PAGES_EXHAUSTED_NOT_GLOBAL':
            limitations.append('At least one inventory source is unavailable or incomplete.')
        if review:
            review_count += 1
        if quoted is None:
            unpriced_count += 1
        if verified:
            verified_count += 1
        assessments.append({
          'asset_id':asset.get('id'), 'chain':network,
          'E01_discovery_status':'DISCOVERED_IN_BOUNDED_SCAN',
          'E02_verification_status':'VERIFIED_ONCHAIN_BALANCE_AT_BLOCK' if verified else
                                    'INDEXER_REPORTED_OR_RPC_UNAVAILABLE',
          'E03_data_completeness':src_status,
          'E04_source_provenance':source,
          'E05_source_reliability':'NOT_INDEPENDENTLY_BENCHMARKED',
          'E06_evidence_consistency':'CONFLICTING' if conflict else 'NOT_PROVEN_CONFLICT_FREE',
          'E07_risk_classification':risk,
          'E08_execution_status':'NO_TRANSACTION_OR_SIMULATION_PERFORMED',
          'E09_confidence':'HIGH_FOR_RECORDED_BALANCE_ONLY' if verified else 'LOW_UNVERIFIED',
          'E10_freshness':{'snapshot_block':c.get('block') if verified else None,
                          'observed_at_unix':scan.get('timestamp'),
                          'live_quote_timestamp_unavailable':True},
          'E11_limitations':limitations,
          'E12_recommended_action':('Check contract and token provenance on an independent explorer; '
                                    'do not interact with unsolicited token links.' if review else
                                    'Review the token contract and coverage before making financial decisions.'),
          'priced_usd_partial':quoted,
          'valuation_explanation':value_note,
        })
    statuses = {}
    for row in chains:
        c = row.get('coverage') or {}
        statuses[str(row.get('chain'))] = {
            'rpc':c.get('rpc') or 'UNKNOWN',
            'inventory_status':c.get('inventory_status') or 'UNKNOWN',
            'approval_status':c.get('approvals_completeness') or 'UNKNOWN',
            'source_count':len(c.get('inventory_sources') or []),
            'global_discovery_complete':False,
        }
    return {
      'schema':SCHEMA, 'release_status':'DEVELOPMENT_CANDIDATE_NOT_LIVE_CERTIFIED',
      'processing':'DETERMINISTIC_NO_LLM_INVOCATION',
      'privacy':{'external_ai_calls':0,'wallet_connection_required':False,
                 'no_personal_identity_inferred':True,
                 'privacy_audit_status':'NOT_INDEPENDENTLY_VERIFIED'},
      'scope':{'chains_scanned':list(statuses),'global_discovery_complete':False,
               'approval_discovery_complete':False,
               'all_unsupported_chains_absent_not_proven':True},
      'asset_assessments':assessments,
      'measured_counts':{'observed_asset_records':len(assessments),
                         'balance_verified_at_known_block':verified_count,
                         'without_verified_price':unpriced_count,
                         'requires_review':review_count},
      'chain_coverage':statuses,
      'financial_claims':{'recoverable_value':'UNKNOWN',
                          'liquidity':'NOT_ASSESSED',
                          'total_assets_complete':False,
                          'unpriced_assets_zero_usd':False},
      'user_summary':{
          'main':f'{len(assessments)} asset record(s) observed in the supported scan scope; unobserved assets may still exist.',
          'next':'Review unverified assets and risk signals; check source coverage before acting.',
          'safety_verdict':'NOT_PROVIDED',
          'zero_approvals_means_safe':False,
      },
      'model_routing':{'implemented':False, 'model_consensus_used_as_evidence':False},
    }
