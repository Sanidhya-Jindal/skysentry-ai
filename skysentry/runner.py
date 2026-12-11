"""Run several watch days in a row, carrying site memory (what the operator taught) from day to day."""
import copy
import os

from .evaluate import score_day, operator_feedback
from .memory import SiteMemory
from .pipeline import DayRun, Config, HERE
from .rules import load_rules
from .world import load_yaml

SCEN = os.path.join(HERE, "scenarios")


def load_site():
    return load_yaml(os.path.join(SCEN, "site.yaml"))


def load_day(d):
    return load_yaml(os.path.join(SCEN, f"day{d}.yaml"))


def run_days(cfg: Config = None, days=(1, 2, 3)):
    cfg = cfg or Config()
    site = load_site()
    rules = load_rules(os.path.join(SCEN, "rules.yaml"), loiter_min=cfg.loiter_min)
    sitemem = SiteMemory(site)
    out = []
    for d in days:
        sc = load_day(d)
        run = DayRun(sc, site, rules, sitemem if cfg.feedback else SiteMemory(site), cfg)
        res = run.run()
        res["score"] = score_day(res, sc)
        res["site_memory_before"] = copy.deepcopy(sitemem.to_dict())
        res["verdicts"] = operator_feedback(res, sc, run.world.actors, sitemem, apply=cfg.feedback)
        res["site_memory_after"] = copy.deepcopy(sitemem.to_dict())
        out.append(res)
    return out, sitemem
