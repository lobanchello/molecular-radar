from .clinicaltrials import ClinicalTrialsAdapter
from .dailymed import DailyMedAdapter
from .errors import UnsupportedOperation
from .fda import FDAAdapter
from .manual import ManualImportAdapter
from .pubchem import PubChemAdapter
from .pubmed import PubMedAdapter

MANUAL_KEYS = (
    "jrct",
    "pmda",
    "mhlw",
    "cde",
    "nmpa",
    "chictr",
    "company_visen",
    "company_astrazeneca",
    "grls",
    "patents",
    "fda_labels",
    "pmc",
)


class AdapterRegistry:
    def __init__(self):
        self._adapters = {}

    def register(self, adapter):
        if adapter.key in self._adapters:
            raise ValueError("Duplicate adapter key")
        self._adapters[adapter.key] = adapter

    def get(self, key):
        try:
            return self._adapters[key]
        except KeyError:
            raise UnsupportedOperation("Adapter not registered") from None

    def keys(self):
        return tuple(sorted(self._adapters))


def build_registry(http, manual_batches=None, *, ncbi_email=None):
    registry = AdapterRegistry()
    for cls in (ClinicalTrialsAdapter, FDAAdapter, DailyMedAdapter, PubChemAdapter):
        registry.register(cls(http))
    registry.register(PubMedAdapter(http, email=ncbi_email))
    for key in MANUAL_KEYS:
        registry.register(ManualImportAdapter(key, (manual_batches or {}).get(key, ())))
    return registry
