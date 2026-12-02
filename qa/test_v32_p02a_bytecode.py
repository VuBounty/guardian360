"""Offline canonical runtime observations; fixtures do not attest live chains."""
import hashlib
import sys
from pathlib import Path
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))
from subject_v3 import classify_code, canonical_clone_target

# Independent fixed fixture assembled from ERC-1167 runtime, not production constants.
RUNTIME = '363d3d373d3d3d363d73' + '1234567890abcdef1234567890abcdef12345678' + '5af43d82803e903d91602b57fd5bf3'
TARGET = '0x1234567890abcdef1234567890abcdef12345678'

@pytest.mark.parametrize('code', [None, 0, b'0x', [], {}, '', '0X60', '0x0', '0xabc',
                                  '0xZZ', '0x60  ', '0x  60', '0x60\t\t00', '0x\n\n',
                                  '0x60\r\n', '0x６０', '0x+1', '0x'+'ef0100'+'gg'*20])
def test_malformed_rpc_code_unknown(code):
    result = classify_code(code, 123)
    assert result['state'] == result['evidence_status'] == 'UNKNOWN'
    assert result['bytecode_sha256'] is None and result['delegate'] is None
    assert 'canonical_erc1167' not in result


def test_empty_code_is_not_eoa_proof():
    result = classify_code('0x', 123)
    assert result['state'] == 'NO_CODE_AT_BLOCK'
    assert result['evidence_status'] == 'VERIFIED'
    assert 'canonical_erc1167' not in result


@pytest.mark.parametrize('digits', [RUNTIME, RUNTIME.upper()])
def test_exact_runtime_match(digits):
    result = classify_code('0x'+digits, 123)
    assert result['state'] == 'CONTRACT_CODE_PRESENT'
    assert result['block_number'] == 123 and result['bytecode_length'] == 45
    assert result['bytecode_sha256'] == hashlib.sha256(bytes.fromhex(digits)).hexdigest()
    assert result['delegate'] is None
    assert result['issuer_authenticated'] is False and result['authority_verified'] is False
    match = result['canonical_erc1167']
    assert match['state'] == 'EXACT_RUNTIME_MATCH' and match['embedded_target'] == TARGET
    assert match['evidence_status'] == 'VERIFIED'
    assert match['scope'] == 'CANONICAL_45_BYTE_RUNTIME_ONLY'
    assert match['target_code_status'] == match['effective_execution_status'] == match['authority_status'] == 'UNKNOWN'


@pytest.mark.parametrize('digits', [RUNTIME[:-2], RUNTIME+'00', '00'+RUNTIME, RUNTIME[:20],
                                    RUNTIME.replace('363d','373d',1), RUNTIME[:-2]+'00',
                                    '6000', '00', 'ef0100'+'aa'*21,
                                    '3d602d80600a3d3981f3'+RUNTIME])
def test_noncanonical_runtime_does_not_claim_proxy_absence(digits):
    result = classify_code('0x'+digits, 123)
    assert result['state'] == 'CONTRACT_CODE_PRESENT'
    match = result['canonical_erc1167']
    assert match['state'] == 'NOT_MATCHED' and match['embedded_target'] is None
    assert match['effective_execution_status'] == match['authority_status'] == 'UNKNOWN'
    assert 'does not rule out' in match['limitations']


@pytest.mark.parametrize('address', ['00'*20, 'ff'*20, '00'*19+'01'])
def test_embedded_address_is_observation_even_if_zero(address):
    raw = bytes.fromhex(RUNTIME[:20]+address+RUNTIME[60:])
    assert canonical_clone_target(raw) == '0x'+address
    match = classify_code('0x'+raw.hex(), 123)['canonical_erc1167']
    assert match['target_code_status'] == 'UNKNOWN'
    assert match['authority_status'] == 'UNKNOWN'


def test_7702_designation_stays_separate():
    result = classify_code('0xEF0100'+'ab'*20, 123)
    assert result['state'] == 'EIP7702_DELEGATION' and result['delegate'] == '0x'+'ab'*20
    assert 'canonical_erc1167' not in result
    assert result['authority_verified'] is False


def test_each_fixed_opcode_byte_is_required():
    raw = bytes.fromhex(RUNTIME)
    for i in list(range(10))+list(range(30,45)):
        altered = bytearray(raw)
        altered[i] ^= 1
        assert canonical_clone_target(bytes(altered)) is None, i


@pytest.mark.parametrize('code,subject_state,delegation_state,slots', [
    ('0x'+RUNTIME, 'CONTRACT_CODE_PRESENT', 'contract_or_custom_code', 2),
    ('0xef0100'+'gg'*20, 'UNKNOWN', 'unverified', 0),
    ('0xEF0100'+'ab'*20, 'EIP7702_DELEGATION', 'eip7702_delegated', 0),
    ('0x', 'NO_CODE_AT_BLOCK', 'none_detected', 0),
])
def test_chain_scan_uses_same_validated_code_for_both_observations(monkeypatch, code, subject_state, delegation_state, slots):
    import asyncio
    import main
    wallet = '0x'+'a'*40
    calls = []
    # P02a call-count assertion isolates its original classifier; P02b has separate integration tests.
    async def isolated_xray(*args): return {'resolution_state': 'NOT_TESTED_IN_P02A'}
    monkeypatch.setattr(main, 'resolve_contract', isolated_xray)
    monkeypatch.setenv('INDEXER_BASE', '')
    monkeypatch.delenv('MORALIS_API_KEY', raising=False)
    monkeypatch.setattr(main, 'alchemy_enabled', lambda key: False)
    monkeypatch.setattr(main, 'alchemy_nft_enabled', lambda key: False)
    async def rpc(client, url, method, params):
        calls.append(method)
        if method == 'eth_getCode':
            assert params == [wallet, hex(123)]
            return code
        if method == 'eth_getStorageAt':
            assert params[0] == wallet and params[-1] == hex(123)
            return '0x'+'00'*32
        return {'eth_chainId': hex(8453), 'eth_blockNumber': hex(123), 'eth_getBalance': hex(1)}[method]
    async def valuation(*args):
        return [], {'balance_verification_failures':0, 'price_service':'no_quote'}
    async def enrich(client, key, tokens): return tokens, {}
    async def price(*args): return None, 'no_quote'
    async def logs(*args): return [], {'status':'none'}
    async def allowance(*args): return None
    for name, fn in [('rpc',rpc),('reconcile_assets',valuation),('enrich_tokens',enrich),
                     ('native_usd_quote',price),('fetch_rpc_logs',logs),('scan_permit2',logs),
                     ('check_candidate',allowance)]:
        monkeypatch.setattr(main, name, fn)
    out = asyncio.run(main.scan_chain(None, 'base', main.CHAINS['base'], wallet))
    assert out['subject_intelligence']['state'] == subject_state
    assert out['delegation']['status'] == delegation_state
    assert out['native_status'] == 'verified' and out['block'] == 123
    assert calls.count('eth_getCode') == 1 and calls.count('eth_getStorageAt') == slots
    assert set(calls) <= {'eth_chainId','eth_blockNumber','eth_getBalance','eth_getCode','eth_getStorageAt'}
    if subject_state == 'CONTRACT_CODE_PRESENT':
        assert out['subject_intelligence']['canonical_erc1167']['embedded_target'] == TARGET
