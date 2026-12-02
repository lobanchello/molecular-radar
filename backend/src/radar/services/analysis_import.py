"""Atomic expert import. Reuses all existing ACL and domain-service validation."""

from sqlalchemy import select

from radar.core.exceptions.candidates import CandidateNotInRunError
from radar.db.models import Dossier, MarketScenario, Recommendation, Run
from radar.pipeline.analysis_rules import RULES_VERSION, comparability, recommend
from radar.pipeline.logic import digest
from radar.repositories.snapshots import SnapshotRepository
from radar.repositories.source_records import SourceRecordRepository
from radar.schemas.analysis_import import AnalysisImportResult
from radar.schemas.dossiers import DossierCreate, DossierPatch
from radar.schemas.market import CalculateRequest, ScenarioRead
from radar.schemas.recommendations import RecommendationCreate, RecommendationRead
from radar.services._common import by_id, frozen_run, items, operation, require_valid
from radar.services.access import AccessService
from radar.services.claims import ClaimService
from radar.services.dossiers import DossierService
from radar.services.market import MarketService
from radar.services.recommendations import RecommendationService


class AnalysisImportService:
    def __init__(self,session):
        self.session=session

    async def response(self,dossier,*,current_user,replayed=False):
        d=await DossierService(self.session).get_by_id(dossier.id,current_user=current_user)
        scenarios=(await self.session.scalars(select(MarketScenario).where(MarketScenario.dossier_id==dossier.id).order_by(MarketScenario.kind,MarketScenario.version))).all()
        latest={s.kind:s for s in scenarios}
        recommendations=(await self.session.scalars(select(Recommendation).where(Recommendation.dossier_id==dossier.id).order_by(Recommendation.created_at,Recommendation.id))).all()
        missing=[]
        for k in ("target_cohort","russian_alternatives","patent_assessment","technology"):
            if getattr(d.content,k) is None: missing.append(k)
        if set(latest)!={"low","base","high"}: missing.append("market_scenarios")
        if not recommendations: missing.append("recommendation")
        return AnalysisImportResult(dossier=d,scenarios=[ScenarioRead.model_validate(latest[k]) for k in ("low","base","high") if k in latest],recommendation=RecommendationRead.model_validate(recommendations[-1]) if recommendations else None,missing=missing,replayed=replayed)

    @operation
    async def apply(self,run_id,payload,*,current_user):
        await AccessService(self.session).require_run_write(run_id,current_user)
        # Lock root run to serialize same import request; no model/network calls in transaction.
        await self.session.scalar(select(Run.id).where(Run.id==run_id).with_for_update())
        run,result=await frozen_run(self.session,run_id)
        require_valid(run.status in {"completed","partial"},"Completed release required")
        by_id(items(result,"candidates"),payload.candidate_id,CandidateNotInRunError)
        fingerprint=digest(payload.model_dump(mode="json"))
        old=(await self.session.scalars(select(Dossier).where(Dossier.run_id==run_id,Dossier.candidate_id==payload.candidate_id))).all()
        for d in old:
            meta=(d.content.get("world_context") or {}).get("analysis_import") or {}
            if meta.get("request_id")==str(payload.request_id):
                require_valid(meta.get("sha256")==fingerprint,"Import request ID reused with different content")
                return await self.response(d,current_user=current_user,replayed=True)
        records=SourceRecordRepository(self.session)
        snapshot=SnapshotRepository(self.session)
        for claim in payload.claims:
            if claim.source_record_id:
                require_valid(await snapshot.contains_record(run.snapshot_id,claim.source_record_id),"Claim evidence not in snapshot")
                record=await records.get_by_id(claim.source_record_id)
                require_valid(record is not None,"Claim source unavailable")
                if claim.excerpt:
                    require_valid(claim.excerpt in record.content,"Claim excerpt is not literal source text")
            if claim.status=="verified":
                require_valid(bool(claim.excerpt and claim.source_record_id),"Explicit expert verification requires source excerpt")
        ds=DossierService(self.session)
        dossier=await ds.create(DossierCreate(run_id=run_id,candidate_id=payload.candidate_id,disease_id=run.disease_id,cohort_id=payload.cohort_id),current_user=current_user)
        content=dossier.content.model_dump(mode="json")
        # Cross-candidate matrix: comparisons are descriptive; no automatic efficacy ranking.
        content["comparability"]=comparability(items(result,"studies"))
        content["world_context"]={**(content.get("world_context") or {}),"analysis_import":{"request_id":str(payload.request_id),"sha256":fingerprint,"rules_version":RULES_VERSION}}
        content["limitations"]=list(dict.fromkeys([*content["limitations"],"Imported claims need human review unless explicitly verified by the authenticated expert."]))
        await ds.update(dossier.id,DossierPatch(reason=payload.reason,content=content),current_user=current_user)
        for claim in payload.claims:
            await ClaimService(self.session).create(dossier.id,claim,current_user=current_user)
        created={}
        for kind in ("low","base","high"):
            if kind not in payload.scenarios: continue
            created[kind]=await MarketService(self.session).create_scenario(CalculateRequest(dossier_id=dossier.id,kind=kind,inputs=payload.scenarios[kind]),current_user=current_user)
        if payload.decision:
            v=payload.decision
            # Inputs are expert-supplied; a rule-generated proposal is always conditional.
            if v.clinical in {"positive_confirmed","negative"} or v.rights!="unknown" or v.demand=="supported":
                require_valid(bool(v.evidence_refs),"Substantive decision factors require evidence")
            action,rule_reason=recommend(clinical=v.clinical,rights=v.rights,technology=v.technology,demand=v.demand)
            await RecommendationService(self.session).create(RecommendationCreate(dossier_id=dossier.id,market_scenario_id=created["base"].id if "base" in created else None,action=action,rationale={"clinical":{"basis":v.clinical_basis,"status":v.clinical,"rule":rule_reason,"version":RULES_VERSION},"russian_demand":v.russian_demand,"legal":v.legal_basis,"technology":v.technology_basis,"evidence_refs":v.evidence_refs},main_risk=v.main_risk,reconsider_if=v.reconsider_if,conditional=True),current_user=current_user)
        row=await self.session.get(Dossier,dossier.id)
        return await self.response(row,current_user=current_user)
