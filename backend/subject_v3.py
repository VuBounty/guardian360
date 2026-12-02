"""Read-only EVM account/contract evidence at a chain-specific block.

Never claim that code presence proves an issuer, an administrator, or security.
Bytecode SHA-256 is an ordinary local fingerprint, NOT Ethereum's keccak codehash.
"""
from __future__ import annotations
import hashlib
import re

EIP1967_IMPLEMENTATION = '0x360894a13ba1a3210667c828492db98dca3e2076cc3735a920a3ca505d382bbc'
EIP1967_ADMIN = '0xb53127684a568b3173ae13b9f8a6016e019aada8fadb842e8b2467f1eeca6103'
ADDR = re.compile(r'^0x[0-9a-fA-F]{40}$')
RPC_BYTECODE = re.compile(r'0x[0-9a-fA-F]*')
ERC1167_PREFIX = bytes.fromhex('363d3d373d3d3d363d73')
ERC1167_SUFFIX = bytes.fromhex('5af43d82803e903d91602b57fd5bf3')


def canonical_clone_target(raw: bytes) -> str | None:
    """Return the embedded address only for the complete canonical 45-byte runtime.

    Not a general proxy detector: optimized variants, immutable arguments,
    arbitrary DELEGATECALL and storage-based proxies are deliberately unsupported.
    """
    if (len(raw) == 45 and raw.startswith(ERC1167_PREFIX)
            and raw.endswith(ERC1167_SUFFIX)):
        return '0x' + raw[10:30].hex()
    return None


def classify_code(code: str, block: int | None) -> dict:
    """Classify *observed* on-chain code, not an inferred wallet owner."""
    unknown={'state':'UNKNOWN','evidence_status':'UNKNOWN','block_number':block,
             'method':'eth_getCode','bytecode_sha256':None, 'delegate':None}
    if (not isinstance(code, str) or not RPC_BYTECODE.fullmatch(code)
            or (len(code) - 2) % 2):
        return unknown
    try:
        raw=bytes.fromhex(code[2:])
    except ValueError:
        return unknown
    if not raw:
        return {**unknown,'state':'NO_CODE_AT_BLOCK','evidence_status':'VERIFIED'}
    # EOAs with EIP-7702 delegation expose an EF0100 designation, not ordinary runtime code.
    is_7702=len(raw)==23 and raw[:3]==bytes.fromhex('ef0100')
    result = {**unknown,'state':'EIP7702_DELEGATION' if is_7702 else 'CONTRACT_CODE_PRESENT',
            'evidence_status':'VERIFIED','bytecode_sha256':hashlib.sha256(raw).hexdigest(),
            'bytecode_length':len(raw),
            'delegate':('0x'+raw[3:].hex()) if is_7702 else None,
            'issuer_authenticated':False,'authority_verified':False}
    # Preserve the original subject state and delegation fields. A match is
    # a deterministic observation about bytes, not a verification of target code.
    if not is_7702:
        target = canonical_clone_target(raw)
        result['canonical_erc1167'] = {
            'state': 'EXACT_RUNTIME_MATCH' if target is not None else 'NOT_MATCHED',
            'evidence_status': 'VERIFIED',
            'method': 'exact_runtime_byte_pattern',
            'scope': 'CANONICAL_45_BYTE_RUNTIME_ONLY',
            'embedded_target': target,
            'target_code_status': 'UNKNOWN' if target is not None else None,
            'effective_execution_status': 'UNKNOWN',
            'authority_status': 'UNKNOWN',
            'limitations': ('Byte pattern only; target code, effective behaviour and authority '
                            'are not verified. A non-match does not rule out other proxy types.')}
    return result


def decode_eip1967_storage(slot_value: str, slot_name: str, block: int | None) -> dict:
    """Only a nonzero 32-byte storage observation. It cannot prove the proxy uses it."""
    evidence={'slot':slot_name,'block_number':block,'method':'eth_getStorageAt',
              'evidence_status':'UNKNOWN','value_address':None,
              'meaning':'Storage slot hint; no proof of effective upgrade/owner authority.'}
    if not isinstance(slot_value,str) or not re.fullmatch(r'0x[0-9a-fA-F]{64}',slot_value):
        return evidence
    if int(slot_value,16)==0:
        return {**evidence,'evidence_status':'VERIFIED','state':'EMPTY_SLOT'}
    # A candidate address must be left-padded with exactly 12 zero bytes.
    if int(slot_value[2:26],16)!=0:
        return {**evidence,'evidence_status':'CONFLICTING','state':'NON_ADDRESS_SLOT_VALUE'}
    address='0x'+slot_value[-40:].lower()
    return {**evidence,'evidence_status':'SUPPORTED','state':'POTENTIAL_EIP1967_ADDRESS',
            'value_address':address}
