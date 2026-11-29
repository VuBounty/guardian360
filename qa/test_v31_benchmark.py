import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'benchmark'))
from g360_bf_v31 import evaluate, METRICS


def case():
    return {'meta':{'chain_id':1,'block_number':123,'block_hash':'0x'+'a'*64,
                    'reference_verified_independently':True},
            'ground_truth':{'assets_complete_for_scope':True, 'assets':[
                {'chain_id':1,'standard':'ERC-20','contract':'0x'+'b'*40}]},
            'guardian':{'assets':[]}}


def test_unverified_case_cannot_produce_recall():
    c=case();c['meta']['reference_verified_independently']=False
    o=evaluate(c)
    assert o['metrics']['B01']['status']=='NOT_EVALUABLE'
    assert o['metrics']['B03']['status']=='NOT_EVALUABLE'
    assert not o['benchmark_is_proof_of_superiority']


def test_fixed_block_reference_enables_only_scoped_metrics():
    o=evaluate(case())
    assert len(o['metric_names'])==18
    assert o['metrics']['B01']['value']==0
    assert o['metrics']['B02']['value']==1.0
    assert o['metrics']['B11']['status']=='NOT_EVALUABLE'
    assert o['metrics']['B17']['status']=='NOT_EVALUABLE'


def test_error_transparency_only_from_reviewed_scenarios():
    c=case();c['checked_failure_scenarios']=[{'result':'DISCLOSED'},{'result':'SILENT'}]
    o=evaluate(c)
    assert o['metrics']['B13']['value']==0.5


def test_missing_block_pin_never_generates_metrics():
    c=case();del c['meta']['block_hash']
    o=evaluate(c)
    assert o['metrics']['B01']['status']=='NOT_EVALUABLE'


def test_asset_miss_is_not_risk_false_negative_rate():
    o=evaluate(case())
    assert o['metrics']['B10']['status']=='NOT_EVALUABLE'
    assert o['metrics']['B09']['status']=='NOT_EVALUABLE'


def test_scoped_independent_risk_truth_can_calculate_finding_metrics():
    c=case()
    c['ground_truth']['risk_findings_complete_for_scope']=True
    c['ground_truth']['risk_findings']=[{'fingerprint':'chain1:contractX:riskY'}]
    c['guardian']['risk_findings']=[{'fingerprint':'chain1:contractX:riskZ'}]
    o=evaluate(c)
    assert o['metrics']['B08']['value']==0
    assert o['metrics']['B09']['value']==1
    assert o['metrics']['B10']['value']==1
