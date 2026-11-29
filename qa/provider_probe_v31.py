import asyncio
import json
import os
from pathlib import Path
import sys
import tempfile
from urllib.parse import urlsplit
import httpx

ROOT=Path(sys.argv[1]); WORK=ROOT/'worktrees/v31-p0-reconcile'
REPORT=ROOT/'reports/v3.1-live/PROVIDER_DIAGNOSTICS.json'
sys.path.insert(0,str(WORK/'backend'))
import main

PRECOMPILE='0x'+'0'*39+'1'
ALLOWED={'base.blockscout.com','arbitrum.blockscout.com','eth.blockscout.com','api.blockscout.com'}
CHECKS=[]
for chain in ('ethereum','bsc','base','arbitrum'):
    default=main.CHAINS[chain]['indexer']
    effective=os.getenv('INDEXER_'+chain.upper(),default)
    host=urlsplit(effective).hostname
    if host=='blockscout.routescan.io':
        CHECKS.append((chain,'configured','REQUIRES_PAID_ROUTESCAN_BLOCKSCOUT',None))
    elif urlsplit(effective).scheme!='https' or host not in ALLOWED:
        CHECKS.append((chain,'configured','NOT_PROBED_UNRECOGNISED_ENDPOINT',None))
    else:
        CHECKS.append((chain,'configured',host,effective))
    if chain!='ethereum':
        CHECKS.append((chain,'blockscout_pro_public_probe','api.blockscout.com',
                       f'https://api.blockscout.com/{main.CHAINS[chain]["id"]}/api/v2'))

async def probe(client, entry):
    chain,role,host,base=entry
    row={'chain':chain,'role':role,'host':host,'routes':{}}
    if base is None:
        return row
    for label,path in [('stats','/stats'),('token_list',f'/addresses/{PRECOMPILE}/tokens')]:
        try:
            params={'type':'ERC-20'} if label=='token_list' else None
            resp=await client.get(base.rstrip('/')+path,params=params)
            item={'http':resp.status_code}
            if resp.status_code==200:
                try:
                    data=resp.json()
                    if label=='token_list':
                        item['shape']='items_list' if isinstance(data,dict) and isinstance(data.get('items'),list) else 'unexpected'
                    else:
                        item['shape']='json_object' if isinstance(data,dict) else 'unexpected'
                except (ValueError,TypeError):
                    item['shape']='not_json'
            row['routes'][label]=item
        except httpx.TimeoutException:
            row['routes'][label]={'error':'TIMEOUT'}
        except httpx.ConnectError:
            row['routes'][label]={'error':'CONNECT_ERROR'}
        except httpx.HTTPError:
            row['routes'][label]={'error':'HTTP_CLIENT_ERROR'}
    return row

async def run():
    async with httpx.AsyncClient(timeout=9.0,follow_redirects=False,
                  limits=httpx.Limits(max_connections=6)) as client:
        return await asyncio.gather(*(probe(client,x) for x in CHECKS))

rows=asyncio.run(run())
REPORT.parent.mkdir(parents=True,exist_ok=True)
report={'version':'V3.1 ACTIVE DEVELOPMENT','purpose':'PROVIDER_HTTP_SHAPE_DIAGNOSIS',
        'test_address':'PUBLIC_PRECOMPILE_NOT_USER_WALLET',
        'moralis_key_in_this_process':bool(os.getenv('MORALIS_API_KEY')),
        'routescan_key_in_this_process':bool(os.getenv('BLOCKSCOUT_API_KEY')),
        'provider_probes':rows,'public_release':'HOLD'}
with tempfile.NamedTemporaryFile(mode='w',dir=REPORT.parent,prefix='.provider-',delete=False) as f:
    os.chmod(f.name,0o600)
    json.dump(report,f,indent=2);f.write('\n'); temp=f.name
os.replace(temp,REPORT)
for row in rows:
    print(row['chain'],row['role'],row['host'],
          ' '.join(f'{k}={v.get("http",v.get("error"))}/{v.get("shape","-")}' for k,v in row['routes'].items()))
print('MORALIS CONFIGURED IN PROCESS:',report['moralis_key_in_this_process'])
print('REPORT:',REPORT)
print('NO USER ADDRESS | NO SECRETS | NO PUSH | NO DEPLOY')
