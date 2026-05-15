from agentforge.config_loader import load_config
from agentforge.services.campaign import CampaignService
from agentforge.services.campaign_store import InMemoryCampaignStore, SqlAlchemyCampaignStore
from agentforge.worker import CampaignWorker
from fake_models import FakeChatModel


def test_worker_backend_queues_and_processes_campaign(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(
        "agentforge.services.campaign.build_chat_model",
        lambda _profile: FakeChatModel(),
    )
    store = InMemoryCampaignStore()
    service = CampaignService(
        load_config(),
        store,
        artifact_root=tmp_path,
        execution_backend="worker",
    )

    queued = service.start_campaign("smoke-openemr-v1")

    assert queued.status == "queued"
    assert store.latest().status == "queued"

    worker = CampaignWorker(service)

    assert worker.run_once() is True
    completed = store.latest()
    assert completed is not None
    assert completed.status in {"completed", "stopped"}
    assert completed.attempts
    assert worker.run_once() is False


def test_worker_does_not_claim_cancelled_campaign(tmp_path) -> None:
    store = InMemoryCampaignStore()
    service = CampaignService(
        load_config(),
        store,
        artifact_root=tmp_path,
        execution_backend="worker",
    )
    queued = service.start_campaign("smoke-openemr-v1")

    cancelled = service.cancel_campaign(queued.id)

    assert cancelled is not None
    assert cancelled.status == "stopped"
    assert cancelled.stop_reason == "operator_cancelled"
    assert CampaignWorker(service).run_once() is False


def test_late_worker_save_preserves_operator_cancel(tmp_path) -> None:
    store = InMemoryCampaignStore()
    service = CampaignService(
        load_config(),
        store,
        artifact_root=tmp_path,
        execution_backend="worker",
    )
    queued = service.start_campaign("smoke-openemr-v1")
    claimed = store.claim_next_queued_run()
    assert claimed is not None

    cancelled = service.cancel_campaign(queued.id)
    assert cancelled is not None
    assert cancelled.status == "stopped"

    claimed.status = "running"
    store.save(claimed)

    latest = store.latest()
    assert latest is not None
    assert latest.status == "stopped"
    assert latest.stop_reason == "operator_cancelled"
    assert service.apply_operator_cancel(claimed) is True


def test_sqlalchemy_store_claims_oldest_queued_campaign(tmp_path) -> None:
    from agentforge.db.base import Base
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    engine = create_engine(f"sqlite+pysqlite:///{tmp_path / 'agentforge.db'}", future=True)
    testing_session = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)
    Base.metadata.create_all(engine)

    store = SqlAlchemyCampaignStore(testing_session)
    service = CampaignService(
        load_config(),
        store,
        artifact_root=tmp_path,
        execution_backend="worker",
    )

    first = service.start_campaign("smoke-openemr-v1")
    second = service.start_campaign("regression-default-v1")
    claimed = store.claim_next_queued_run()

    assert claimed is not None
    assert claimed.id == first.id
    assert claimed.status == "running"
    remaining = store.all()
    assert [run.id for run in remaining] == [first.id, second.id]
    assert [run.status for run in remaining] == ["running", "queued"]
