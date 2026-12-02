"""RC2 NFT provider schema mismatch, cache-only metadata and explicit partial coverage."""
import asyncio
import httpx
import pytest
import alchemy_inventory_v31 as ai
import main
from test_v31_closure import enable, WALLET, NFT, TOKEN

TYPED={'contract':{'address':NFT,'tokenType':'ERC721'},'tokenId':'1','balance':'1'}
COMPACT={'contractAddress':TOKEN,'tokenId':'2','balance':'1'}

@pytest.mark.parametrize('raw,expected',[(COMPACT,True),({'contract':{'address':NFT},'tokenId':'4','balance':'1'},True),({'contractAddress':TOKEN,'tokenId':'2','balance':'0'},False),({'contractAddress':TOKEN,'tokenId':'bad','balance':'1'},False)])
def test_unresolved_identity(raw,expected):
    assert ai._potential_nft_identity(raw) is expected

@pytest.mark.parametrize('rows,cursor,count', [([COMPACT],None,0),([TYPED,COMPACT],'NEXT',1)])
def test_compact_response_never_exhausted(monkeypatch,rows,cursor,count):
    enable(monkeypatch)
    def handler(req):
        assert req.url.params['withMetadata']=='true'
        assert req.url.params['tokenUriTimeoutInMs']=='0'
        assert not any('filter' in k.lower() for k in req.url.params.keys())
        return httpx.Response(200,json={'ownedNfts':rows,'pageKey':cursor})
    async def check():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            p=await ai.alchemy_nft_index(c,WALLET,'ethereum','https://etherscan.io')
            assert len(p[0])==count and not p[1] and p.next_page_params is None
            assert p.truncated_reason=='NFT_SCHEMA_UNRESOLVED_ROWS:1'
            assert all(n['standard']=='ERC-721' and n['usd_value'] is None for n in p[0])
    asyncio.run(check())

def test_prior_pages_preserved_on_schema_failure(monkeypatch):
    enable(monkeypatch)
    def handler(req):
        return httpx.Response(200,json={'ownedNfts':[COMPACT] if req.url.params.get('pageKey') else [TYPED], 'pageKey':None if req.url.params.get('pageKey') else 'NEXT'})
    async def check():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            p=await ai.alchemy_nft_index(c,WALLET,'base','https://basescan.org')
            assert len(p[0])==1 and p.pages_fetched==2 and not p[1]
            follow=await main.continue_asset_inventory(c,WALLET,'base','alchemy-nft',{'pageKey':'NEXT'})
            assert follow['nft_assets']==[] and not follow['source_pages_exhausted']
            assert follow['truncated_reason']=='NFT_SCHEMA_UNRESOLVED_ROWS:1'
            assert follow['global_completeness']=='NOT_ESTABLISHED'
    asyncio.run(check())

def test_metadata_body_budget(monkeypatch):
    enable(monkeypatch);monkeypatch.setattr(ai,'MAX_NFT_RESPONSE_BYTES',64)
    async def check():
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r:httpx.Response(200,content=b'x'*65))) as c:
            with pytest.raises(ValueError,match='NFT_RESPONSE_BYTE_BUDGET'):
                await ai.alchemy_nft_page(c,WALLET,'base','https://basescan.org')
    asyncio.run(check())

def test_metadata_is_not_exported_or_fetched(monkeypatch):
    enable(monkeypatch);calls=[]
    def handler(req):
        calls.append(req.url.host)
        return httpx.Response(200,json={'ownedNfts':[{**TYPED,'image':{'originalUrl':'https://untrusted.invalid/a'},'raw':{'metadata':{'html':'<script>evil</script>'}}}]})
    async def check():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            p=await ai.alchemy_nft_index(c,WALLET,'base','https://basescan.org')
            assert p[1] and len(p[0])==1 and 'untrusted.invalid' not in str(p[0]) and '<script>' not in str(p[0])
    asyncio.run(check());assert calls==['base-mainnet.g.alchemy.com']

@pytest.mark.parametrize('held,consistent,expected',[(True,True,'SCOPED_TYPED_NFT_POSITIVE_PASS'),(False,True,'HOLD'),(True,False,'HOLD')])
def test_live_positive_control_fixture(monkeypatch,held,consistent,expected):
    import json
    from live_v32_rc2_nft import positive_control, WALLET as OWNER
    enable(monkeypatch);heads=0
    def handler(req):
        nonlocal heads
        if req.method=='GET':
            if req.url.params['withMetadata']=='false':
                return httpx.Response(200,json={'ownedNfts':[COMPACT]})
            return httpx.Response(200,json={'ownedNfts':[TYPED]})
        obj=json.loads(req.content);method=obj['method']
        assert req.headers['Authorization']=='Bearer LOCAL_TEST_ONLY_NOT_A_SECRET'
        if method=='eth_chainId':v='0x1'
        elif method=='eth_getBlockByNumber':
            heads+=1;v={'number':'0x7b','hash':'0x'+('12' if heads==1 or consistent else '34')*32}
        elif method=='eth_call':v='0x'+'0'*24+(OWNER[2:] if held else 'f'*40)
        else:raise AssertionError(method)
        return httpx.Response(200,json={'result':v})
    async def check():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            r=await positive_control(client,'LOCAL_TEST_ONLY_NOT_A_SECRET')
            assert r['status']==expected and r['compact']['typed_parser_accepts']==0
            assert r['typed']['parsed_rows']==1
    asyncio.run(check())
