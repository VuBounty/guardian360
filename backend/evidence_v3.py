"""V3 evidence/coverage projection over EXISTING real read-only scan results.

Pure functions; never fabricate on-chain facts, quotes, market depth or safety verdicts.
No network access, signatures, custody, transactions or provider secrets.
"""
from __future__ import annotations
from typing import Any

STATUSES=('VERIFIED','SUPPORTED','INFERRED','SUSPECTED','CONFLICTING','UNKNOWN','UNAVAILABLE')
CHAINS=('ethereum','bsc','base','arbitrum','avalanche')


def source_names(source: Any) -> list[str]:
    sources=source if isinstance(source,list) else [source]
    return sorted({str(x)[:80] for x in sources if x and str(x)!='None'})


def _claim(status: str, claim: str, chain: dict, methods: list[str], sources: list[str],
           *, contract: str | None = None, details: str = '') -> dict:
    if status not in STATUSES:
        raise ValueError('Unrecognized evidence status')
    return {'status':status,'claim':claim,'chain':chain.get('chain'),
            'chain_id':chain.get('chain_id'),'block_number':chain.get('block'),
            'tx_hash':None,'observed_at_unix':None,'method':methods,'sources':sources,
            'contract':contract, 'details':details}


def project_v3(report: dict) -> dict:
    """Create a non-destructive sidecar; existing V2 holdings and provenance stay intact."""
    chain_rows=report.get('chains') or []
    register=(report.get('asset_register') or {}).get('assets') or []
    by_chain={c.get('chain_id'):c for c in chain_rows}
    evidence=[]
    needs_review=0
    unpriced=0
    unavailable_chains=[]
    chain_states=[]
    for c in chain_rows:
        sources=(c.get('coverage') or {}).get('inventory_sources') or []
        states=[str(s.get('state') or 'unknown') for s in sources]
        incomplete=not states or any(x!='exhausted' for x in states)
        status='UNAVAILABLE' if not states or all(x in ('unavailable','not_configured') for x in states) else ('SUPPORTED' if not incomplete else 'UNKNOWN')
        # An exhausted provider only means its exposed pages ended.
        chain_states.append({'chain':c.get('chain'),'chain_id':c.get('chain_id'),
           'inventory_status':status,'source_pages_exhausted':not incomplete,
           'global_discovery_complete':False,
           'balance_rpc_status':'VERIFIED' if c.get('native_status')=='verified' and c.get('block') is not None else 'UNAVAILABLE',
           'approval_history_complete':False,
           'sources':[{'name':s.get('name'),'state':s.get('state'),
                       'observations':s.get('observations'),
                       'pages_fetched':s.get('pages_fetched'),
                       'truncated_reason':s.get('truncated_reason')} for s in sources]})
        if incomplete:
            unavailable_chains.append(c.get('chain'))
        subject=c.get('subject_intelligence') or {}
        if subject:
            evidence.append(_claim(subject.get('evidence_status','UNKNOWN'),
                'ACCOUNT_CODE_OBSERVATION',c,['eth_getCode'],['configured-rpc'],
                details=subject.get('state','UNKNOWN')))
    for a in register:
        c=by_chain.get(a.get('chain_id'))
        if not c:
            continue
        standard=str(a.get('standard') or '')
        contract=a.get('contract')
        if standard=='NATIVE':
            status='VERIFIED' if a.get('verification')=='VERIFIED' and c.get('block') is not None else 'UNKNOWN'
            method=['eth_getBalance']
            sources=['configured-rpc']
        else:
            verified=a.get('verification')=='VERIFIED' and c.get('block') is not None
            status='VERIFIED' if verified else ('SUPPORTED' if a.get('source') else 'UNKNOWN')
            method=['eth_call(balanceOf)'] if verified and standard=='ERC20' else ['indexer-reported']
            sources=source_names(a.get('source')) or ['source-unknown']
            if verified and 'configured-rpc' not in sources: sources.append('configured-rpc')
        evidence.append(_claim(status,'ASSET_BALANCE_OBSERVATION',c,method,sources,contract=contract,
                               details='Does not prove official issuer, security, or sellability.'))
        if a.get('provider_balance_conflict'):
            evidence.append(_claim('CONFLICTING','INDEXER_BALANCE_DISAGREEMENT',c,
                ['source-comparison'],sources,contract=contract,
                details='Indexer balances conflict; verified RPC value, if present, is a separate observation.'))
        if a.get('value_usd') is None:
            unpriced+=1
            evidence.append(_claim('UNKNOWN','LIQUID_RECOVERABLE_VALUE',c,[],sources,contract=contract,
                    details='Missing quote is not zero USD and is not proof of spam.'))
        if a.get('reasons') or a.get('category') in {'suspected_spam','review'}:
            needs_review+=1
            evidence.append(_claim('SUSPECTED','TOKEN_REVIEW_SIGNAL',c,['heuristic'],sources,contract=contract,
                    details='Signal requires review, not a confirmed scam accusation.'))
    # A discovered live allowance is a verified limited observation only when
    # the scanner actually read on-chain state. An indexer candidate is not.
    for c in chain_rows:
        for permission in c.get('approvals') or []:
            source_evidence=permission.get('evidence') or {}
            # Do not reinterpret network errors or indexer candidate discovery as proof.
            status='SUPPORTED'
            if (isinstance(source_evidence,dict) and
                    any(str(k).lower() in ('block','block_number','rpc','method') for k in source_evidence) and
                    c.get('block') is not None):
                status='VERIFIED'
            claim=_claim(status,'ACTIVE_PERMISSION_OBSERVATION',c,
                         ['on-chain-permission-state' if status=='VERIFIED' else 'bounded-discovery'],
                         source_names(permission.get('discovery')) or ['permission-scanner'],
                         contract=permission.get('token_contract'),
                         details='Spender exposure is not proof of malicious intent. Historical enumeration is incomplete.')
            claim['tx_hash']=(source_evidence.get('tx_hash') if isinstance(source_evidence,dict) else None)
            claim['permission_type']=permission.get('permission_standard') or permission.get('kind')
            claim['spender']=permission.get('spender')
            evidence.append(claim)
    for claim in evidence:
        claim['observed_at_unix']=report.get('timestamp')
    discovered=len(register)
    scope=len(chain_rows)
    incomplete_count=len(unavailable_chains)
    simple={
      'headline':f'{discovered} asset record(s) discovered across {scope} supported network(s).',
      'what_this_means':(
          f'{unpriced} unpriced record(s) were retained. '
          + (f'{incomplete_count} network(s) have incomplete source coverage; more assets may exist. '
             if incomplete_count else 'All queried source pages may have ended; blockchain-wide coverage is still unproven. ')
          + 'Detected assets are not automatically safe, genuine, or sellable.'),
      'what_to_do_next':('Review flagged contracts and allowances, compare explorer records, and avoid interacting '
                         'with unsolicited tokens. This scanner never needs a wallet connection.'),
      'needs_review':needs_review,'unpriced_assets':unpriced,
      'approval_discovery_complete':False,
      'recoverable_value_verified':False,
    }
    return {'schema':'guardian360.evidence.v3.0.dev1','mode':'READ_ONLY',
      'data_origin':'REAL_SCAN_RESPONSE_NOT_SYNTHETIC',
      'evidence_statuses':list(STATUSES),'sources_exhausted_is_complete':False,
      'global_completeness':'NOT_ESTABLISHED','chain_coverage':chain_states,
      'claims':evidence,'simple':simple,'advanced':{'asset_count':discovered,
      'reported_chains':list(c.get('chain') for c in chain_rows),
      'issuer_authentication':'NOT_IMPLEMENTED',
      'sellability_simulation':'NOT_IMPLEMENTED',
      'wallet_cluster_attribution':'NOT_IMPLEMENTED',
      'cross_chain_reconciliation':'NOT_IMPLEMENTED'},
      'forensic':{'evidence_count':len(evidence),
                  'source_provenance':'PER_CLAIM',
                  'limitations':['Claims are derived from existing scan records and need independent live validation.',
                                 'Permission detection is incomplete even if zero approvals are reported.',
                                 'No issuer, liquidity, ownership or recoverable-value guarantee.']},
      'permissions':{'wallet_connection':False,'signatures':False,'transactions':False,'custody':False,
                     'public_revoke':False}}
