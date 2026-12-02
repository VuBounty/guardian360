"""Bounded, single-provider contract code observations. No execution/authority proof."""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import re
import time

from contract_evidence_v32 import OWNER_SELECTOR, decode_owner, project_contract_evidence
from subject_v3 import classify_code, decode_eip1967_storage, EIP1967_IMPLEMENTATION, EIP1967_ADMIN

BEACON_SLOT = '0xa3f0ad74e5423aebfd80d3ef4346578335a9a72aeaee59ff6cb3582b35133d50'
ADDRESS = re.compile(r'0x[0-9a-fA-F]{40}')
HASH = re.compile(r'0x[0-9a-fA-F]{64}')
MAX_EDGES = 4
MAX_CALLS = 12
MAX_SECONDS = 5.0
MAX_CODE_BYTES = 65536


class StopResolution(Exception):
    """Internal bounded termination; no untrusted provider text escapes."""


async def resolve_contract(read, chain_id: int, address: str, block: int,
                           prior_code: str, *, max_calls=MAX_CALLS,
                           max_edges=MAX_EDGES, timeout=MAX_SECONDS) -> dict:
    """Read using a configured RPC closure (no URL from the user).

    Only exact ERC-1167 paths are traversed. EIP-7702 targets are observed,
    not recursively interpreted. Noncanonical bytecode and storage/beacon
    observations never establish an effective implementation. Use block hash
    exclusively; providers without EIP-1898 support yield partial evidence.
    """
    calls = 0
    deadline = time.monotonic() + min(MAX_SECONDS, max(0, timeout))
    max_calls = min(MAX_CALLS, max(0, max_calls))
    max_edges = min(MAX_EDGES, max(0, max_edges))
    out = {'schema': 'guardian360.contract_xray.v1', 'chain_id': chain_id,
           'subject_address': address.lower() if isinstance(address, str) else None,
           'snapshot': {'block_number': block, 'block_hash': None,
                        'consistency': 'UNAVAILABLE', 'method': 'EIP1898_HASH_ONLY'},
           'source': 'configured_chain_rpc', 'independent_corroboration': False,
           'observed_utc': datetime.now(timezone.utc).isoformat(),
           'root_code_comparison': None, 'nodes': [], 'edges': [], 'storage_observations': [], 'beacon_observation': None, 'owner_observation': None,
           'resolution_state': 'UNKNOWN', 'stop_reason': 'NOT_STARTED',
           'effective_execution_status': 'UNKNOWN', 'authority_status': 'UNKNOWN',
           'limitations': ['Single configured source; no independent corroboration or finality proof.',
                           'Exact clone pattern only; arbitrary proxy dispatch and effective authority unverified.',
                           'No-code observations do not exclude precompiles or establish account ownership.'],
           'budget': {'logical_calls': 0, 'transport_attempts': 0, 'max_calls': max_calls,
                      'max_edges': max_edges, 'max_seconds': min(MAX_SECONDS, max(0, timeout))}}

    async def ask(method, params, *, closing=False):
        nonlocal calls
        # Reserve one request for closing header confirmation.
        if calls >= max_calls - (0 if closing else 1):
            raise StopResolution('CALL_BUDGET')
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise StopResolution('TIME_BUDGET')
        calls += 1
        try:
            return await asyncio.wait_for(read(method, params), remaining)
        except TimeoutError:
            raise StopResolution('TIME_BUDGET') from None
        except Exception:
            raise StopResolution('RPC_UNAVAILABLE') from None

    def header_hash(header):
        if (not isinstance(header, dict) or header.get('number') != hex(block)
                or not isinstance(header.get('hash'), str) or not HASH.fullmatch(header['hash'])
                or int(header['hash'], 16) == 0):
            raise StopResolution('INVALID_BLOCK_HEADER')
        return header['hash'].lower()

    def code_observation(value):
        if not isinstance(value, str) or len(value) > 2 + 2*MAX_CODE_BYTES:
            raise StopResolution('INVALID_OR_OVERSIZED_CODE')
        obs = classify_code(value, block)
        if obs['state'] == 'UNKNOWN':
            raise StopResolution('INVALID_OR_OVERSIZED_CODE')
        return obs

    def node(code_address, obs):
        return {'chain_id': chain_id, 'block_number': block,
                'block_hash': out['snapshot']['block_hash'], 'code_address': code_address,
                'storage_address': address, 'storage_context_status': 'CANDIDATE_NOT_EXECUTION_VERIFIED',
                'method': 'eth_getCode',
                'evidence_status': 'SUPPORTED', 'code_state': obs['state'],
                'bytecode_sha256': obs['bytecode_sha256'], 'bytecode_length': obs.get('bytecode_length', 0)}

    tag = None
    try:
        if (not isinstance(address, str) or not ADDRESS.fullmatch(address)
                or type(chain_id) is not int or chain_id <= 0 or type(block) is not int or block < 0):
            raise StopResolution('INVALID_CONTEXT')
        address = address.lower()
        old = code_observation(prior_code)
        initial = header_hash(await ask('eth_getBlockByNumber', [hex(block), False]))
        out['snapshot']['block_hash'] = initial
        out['snapshot']['consistency'] = 'UNCHECKED'
        tag = {'blockHash': initial, 'requireCanonical': True}
        current = address
        obs = code_observation(await ask('eth_getCode', [current, tag]))
        out['nodes'].append(node(current, obs))
        matches = (old['state'], old['bytecode_sha256']) == (obs['state'], obs['bytecode_sha256'])
        out['root_code_comparison'] = {'prior_block_number_observation': {'state': old['state'], 'bytecode_sha256': old['bytecode_sha256']},
            'hash_pinned_observation': {'state': obs['state'], 'bytecode_sha256': obs['bytecode_sha256']},
            'match': matches, 'prior_block_hash': None}
        if not matches:
            raise StopResolution('ROOT_CODE_CONFLICT')
        seen = {current}
        while True:
            if obs['state'] == 'NO_CODE_AT_BLOCK':
                out['stop_reason'] = 'NO_CODE_OBSERVED'
                break
            if obs['state'] == 'EIP7702_DELEGATION':
                # Do not assume fork activation or follow designations through other designations.
                kind = 'EIP7702_DESIGNATION_OBSERVATION'
                target = obs['delegate']
            else:
                target = obs.get('canonical_erc1167', {}).get('embedded_target')
                kind = 'ERC1167_EXACT_RUNTIME_PATTERN'
            if target is None:
                # Read slots on ORIGINAL storage context, never on the code target.
                for name, slot in [('implementation', EIP1967_IMPLEMENTATION),
                                   ('admin', EIP1967_ADMIN), ('beacon', BEACON_SLOT)]:
                    val = await ask('eth_getStorageAt', [address, slot, tag])
                    hint = decode_eip1967_storage(val, name, block)
                    out['storage_observations'].append({**hint, 'storage_address': address,
                        'code_address': current, 'block_hash': initial, 'raw_word': val if isinstance(val, str) and HASH.fullmatch(val) else None,
                        'evidence_status': ('SUPPORTED' if hint['evidence_status'] == 'VERIFIED' else hint['evidence_status']),
                        'original_decode_status': hint['evidence_status']})
                impl, _, beacon = out['storage_observations']
                if impl['value_address'] and beacon['value_address']:
                    out['limitations'].append('Both implementation and beacon slots are nonzero; dispatch unresolved.')
                if beacon['value_address'] and impl.get('state') == 'EMPTY_SLOT':
                    # Fixed standard getter, bounded gas, no signer, no caller impersonation.
                    baddr = beacon['value_address']
                    raw = await ask('eth_call', [{'to': baddr, 'data': '0x5c60da1b', 'gas': '0x186a0'}, tag])
                    decoded = decode_eip1967_storage(raw, 'beacon_implementation_return', block)
                    out['beacon_observation'] = {'beacon_address': baddr, 'method': 'eth_call implementation()',
                        'block_hash': initial, 'value_address': decoded['value_address'],
                        'raw_word': raw if isinstance(raw, str) and HASH.fullmatch(raw) else None,
                        'evidence_status': 'SUPPORTED' if decoded['value_address'] else 'UNKNOWN',
                        'dispatch_verified': False}
                # Only probe the original subject, after a bounded ordinary-code path.
                # Never impersonate a caller or infer authority from the selector result.
                if not (impl['value_address'] and beacon['value_address']):
                    try:
                        raw = await ask('eth_call', [{'to': address, 'data': OWNER_SELECTOR, 'gas': '0x186a0'}, tag])
                        owner = decode_owner(raw)
                    except StopResolution as exc:
                        owner = {'state': 'UNAVAILABLE', 'value_address': None, 'raw_word': None,
                                 'evidence_status': 'UNAVAILABLE', 'reason': str(exc)}
                    out['owner_observation'] = {**owner, 'call_address': address,
                        'method': 'eth_call owner()', 'block_hash': initial, 'authority_verified': False}
                out['stop_reason'] = 'UNSUPPORTED_DISPATCH'
                break
            if len(out['edges']) >= max_edges:
                raise StopResolution('EDGE_BUDGET')
            edge = {'kind': kind, 'from_code_address': current, 'to_code_address': target,
                    'storage_address': address, 'storage_context_status': 'CANDIDATE_NOT_EXECUTION_VERIFIED',
                    'block_hash': initial, 'evidence_status': 'SUPPORTED',
                    'target_code_status': 'UNKNOWN', 'execution_verified': False}
            out['edges'].append(edge)
            if target in seen:
                raise StopResolution('CYCLE')
            target_obs = code_observation(await ask('eth_getCode', [target, tag]))
            out['nodes'].append(node(target, target_obs))
            edge['target_code_status'] = target_obs['state']
            if kind == 'EIP7702_DESIGNATION_OBSERVATION' or target_obs['state'] == 'EIP7702_DELEGATION':
                # A designation encountered in a clone path is not an ordinary clone hop.
                out['stop_reason'] = 'DELEGATION_SEMANTICS_UNRESOLVED'
                break
            seen.add(target)
            current, obs = target, target_obs
        out['resolution_state'] = 'PARTIAL'
    except StopResolution as exc:
        out['stop_reason'] = str(exc)
        out['resolution_state'] = 'CONFLICTING' if str(exc) == 'ROOT_CODE_CONFLICT' else ('PARTIAL' if out['nodes'] else 'UNAVAILABLE')
    finally:
        if tag is not None:
            try:
                end = header_hash(await ask('eth_getBlockByNumber', [hex(block), False], closing=True))
                if end != out['snapshot']['block_hash']:
                    out['snapshot']['consistency'] = 'CONFLICTING'
                    out['resolution_state'] = 'CONFLICTING'
                else:
                    out['snapshot']['consistency'] = 'HASH_MATCH_BEFORE_AFTER_SINGLE_SOURCE'
            except StopResolution:
                out['snapshot']['consistency'] = 'UNAVAILABLE'
            if out['snapshot']['consistency'] != 'HASH_MATCH_BEFORE_AFTER_SINGLE_SOURCE' or out['resolution_state'] == 'CONFLICTING':
                # Retain all observations, but do not claim a consistent execution graph.
                for claim in out['nodes'] + out['edges'] + out['storage_observations'] + ([out['beacon_observation']] if out['beacon_observation'] else []) + ([out['owner_observation']] if out['owner_observation'] else []):
                    claim['evidence_status'] = 'CONFLICTING' if out['resolution_state'] == 'CONFLICTING' else 'UNKNOWN'
        out['budget'].update(logical_calls=calls, transport_attempts=calls)
    out['contract_evidence'] = project_contract_evidence(out)
    return out
