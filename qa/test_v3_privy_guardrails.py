"""PRIVY is an *unverified subject address*, not a seeded accusation."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'backend'))
from evidence_v3 import project_v3
from subject_v3 import classify_code

PRIVY='0x7ce8b09040e3a737c6eb9a179214c694cdbcec14'


def test_privy_address_does_not_auto_authenticate_token_issuer():
    assert len(PRIVY)==42
    code=classify_code('0x60016000',123)
    assert code['issuer_authenticated'] is False
    assert code['authority_verified'] is False


def test_no_clustering_honeypot_listing_or_recovery_claim_without_data():
    report={'address':PRIVY,'asset_register':{'assets':[]},'chains':[]}
    projected=project_v3(report)
    assert projected['advanced']['wallet_cluster_attribution']=='NOT_IMPLEMENTED'
    assert projected['advanced']['sellability_simulation']=='NOT_IMPLEMENTED'
    assert projected['advanced']['issuer_authentication']=='NOT_IMPLEMENTED'
    assert projected['simple']['recoverable_value_verified'] is False


def test_missing_chain_data_is_unknown_not_zero_portfolio():
    projected=project_v3({'address':PRIVY,'asset_register':{'assets':[]},'chains':[]})
    assert projected['global_completeness']=='NOT_ESTABLISHED'
    assert projected['simple']['approval_discovery_complete'] is False
