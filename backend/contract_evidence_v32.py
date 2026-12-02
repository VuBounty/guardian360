"""P03 bounded contract observations. Never infer effective control from a getter."""
from __future__ import annotations
import re

OWNER_SELECTOR = '0x8da5cb5b'
WORD = re.compile(r'0x[0-9a-fA-F]{64}')


def decode_owner(raw):
    """Strict ABI address return, including explicit zero; not ownership proof."""
    result = {'state': 'INVALID_RETURN', 'value_address': None, 'raw_word': None,
              'evidence_status': 'UNKNOWN'}
    if not isinstance(raw, str) or not WORD.fullmatch(raw):
        return result
    result['raw_word'] = raw.lower()
    if int(raw[2:26], 16):
        return {**result, 'state': 'NON_ADDRESS_RETURN'}
    address = '0x' + raw[-40:].lower()
    return {**result, 'state': 'ZERO_ADDRESS_RETURN' if int(address, 16) == 0 else 'ADDRESS_RETURN',
            'value_address': address, 'evidence_status': 'SUPPORTED'}


def project_contract_evidence(out):
    """Project resolver observations without changing legacy wallet evidence.

    IDs are scoped to chain/subject/block and unique within a report. All
    observed values are bounded/validated by the resolver. No network here.
    """
    snap = out.get('snapshot', {})
    common = {'chain_id': out.get('chain_id'), 'subject_address': out.get('subject_address'),
              'block_number': snap.get('block_number'), 'block_hash': snap.get('block_hash'),
              'observed_utc': out.get('observed_utc'), 'source': 'configured_chain_rpc',
              'independent_corroboration': False}
    prefix = f"{common['chain_id']}:{common['subject_address']}:{common['block_hash'] or common['block_number']}"
    claims = []
    def claim(kind, status, method, raw, interpretation, dependencies=(), limitations=()):
        ident = f'{prefix}:{len(claims)}'
        claims.append({**common, 'claim_id': ident, 'kind': kind, 'status': status,
                       'method': method, 'observation': raw, 'dependencies': list(dependencies),
                       'interpretation': interpretation, 'limitations': list(limitations)})
        return ident
    consistency = snap.get('consistency')
    conflict = consistency == 'CONFLICTING' or out.get('resolution_state') == 'CONFLICTING'
    coherent = consistency == 'HASH_MATCH_BEFORE_AFTER_SINGLE_SOURCE' and not conflict
    snapshot_id = claim('SNAPSHOT_CONSISTENCY', 'CONFLICTING' if consistency == 'CONFLICTING' else 'SUPPORTED' if consistency == 'HASH_MATCH_BEFORE_AFTER_SINGLE_SOURCE' else 'UNAVAILABLE',
        'eth_getBlockByNumber', {'consistency': consistency, 'method': snap.get('method')},
        'Matching headers from one configured source are not proof of finality or independent verification.')
    def status(obs):
        value = obs.get('evidence_status', 'UNKNOWN')
        if conflict: return 'CONFLICTING'
        if not coherent: return 'UNAVAILABLE' if value == 'UNAVAILABLE' else 'UNKNOWN'
        return value if value in ('SUPPORTED','UNKNOWN','CONFLICTING','UNAVAILABLE') else 'UNKNOWN'
    node_ids = {}
    for n in out.get('nodes', []):
        node_ids[n['code_address']] = claim('CODE_OBSERVATION', status(n), 'eth_getCode',
            {k:n.get(k) for k in ('code_address','storage_address','storage_context_status','code_state','bytecode_sha256','bytecode_length')},
            'Observed code fingerprint (SHA-256), not an Ethereum codehash or proof of ownership.', [snapshot_id])
    for e in out.get('edges', []):
        claim('CODE_PATH_HINT', status(e), 'runtime_pattern',
              {k:e.get(k) for k in ('kind','from_code_address','to_code_address','storage_address','target_code_status')},
              'A bounded code relationship, not proof of arbitrary dispatch or execution.',
              [snapshot_id]+[node_ids[a] for a in (e['from_code_address'],e['to_code_address']) if a in node_ids])
    comparison = out.get('root_code_comparison')
    if comparison:
        claim('ROOT_CODE_COMPARISON', 'CONFLICTING' if not comparison['match'] or conflict else 'SUPPORTED' if coherent else 'UNKNOWN',
              'eth_getCode observation comparison', comparison,
              'Prior observation used block number only; a mismatch is retained rather than averaged.',
              [snapshot_id]+([node_ids[common['subject_address']]] if common['subject_address'] in node_ids else []))
    authority_ids = []
    for s in out.get('storage_observations', []):
        cid = claim('ADMIN_SLOT_OBSERVATION' if s['slot']=='admin' else 'PROXY_SLOT_OBSERVATION', status(s), 'eth_getStorageAt',
            {k:s.get(k) for k in ('slot','storage_address','code_address','raw_word','state','value_address','original_decode_status')},
            'Storage value is a hint only; a nonzero address does not establish effective authority and zero does not establish immutability.',
            [snapshot_id]+([node_ids[s['code_address']]] if s['code_address'] in node_ids else []))
        authority_ids.append(cid)
    b = out.get('beacon_observation')
    if b:
        authority_ids.append(claim('BEACON_GETTER_OBSERVATION', status(b), 'eth_call implementation()',
            {k:b.get(k) for k in ('beacon_address','raw_word','value_address')},
            'Getter result does not prove proxy dispatch.', [snapshot_id]))
    o = out.get('owner_observation')
    if o:
        authority_ids.append(claim('OWNER_GETTER_OBSERVATION', status(o), 'eth_call owner()',
            {k:o.get(k) for k in ('state','value_address','raw_word','call_address','reason')},
            'Return value only. A zero address does not prove renunciation; a nonzero address does not establish effective control.',
            [snapshot_id]+([node_ids[o['call_address']]] if o.get('call_address') in node_ids else []),
            ['Fixed selector, bounded gas, no explicit caller; result may be caller-dependent or fallback-generated.']))
    claim('EFFECTIVE_AUTHORITY', 'UNKNOWN', 'bounded_evidence_assessment',
          {'effective_control_verified':False,'capabilities_verified':False,'renunciation_verified':False},
          'Effective control remains unresolved: validated execution, access checks and state semantics are required.',
          [snapshot_id]+authority_ids, ['Admin and owner may be distinct roles; their difference is not automatically a contradiction.'])
    return {'schema':'guardian360.contract_evidence.v1', 'claims': claims,
            'authority': {'effective_control_status':'UNKNOWN','administrative_capabilities_status':'UNKNOWN',
                          'ownership_renunciation_status':'UNKNOWN','independent_corroboration':False,
                          'observation_claim_ids':authority_ids}, 'complete':False}
