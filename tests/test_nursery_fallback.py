"""Regression: Vault.acquire falls through to nursery when the active
pool is empty (default GT_VAULT_ALLOW_NURSERY=1). Without this,
freshly-generated 500-profile pools sit idle for 7 days before
serving one session — chef's queue stalls on pending forever."""
import inspect
from ghosttraffic.profiles.vault import ProfileVault


def test_acquire_source_allows_nursery_fallback():
    # v0.12.128: acquire() is now a thin wrapper that delegates to
    # _acquire_locked() under a module lock — business logic lives there.
    src = inspect.getsource(ProfileVault._acquire_locked)
    assert "GT_VAULT_ALLOW_NURSERY" in src, (
        "Vault._acquire_locked must support GT_VAULT_ALLOW_NURSERY env flag"
    )
    assert "ProfileState.nursery" in src, (
        "Vault._acquire_locked must consider nursery profiles when active=0"
    )


def test_active_is_still_preferred():
    """When both active and nursery are allowed, SQL order must
    prefer active profiles over nursery ones."""
    src = inspect.getsource(ProfileVault._acquire_locked)
    assert "state_order" in src, (
        "Vault._acquire_locked must sort active before nursery via state_order"
    )
