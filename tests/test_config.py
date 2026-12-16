import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from roster import config
from roster.config import ConfigError

GLOBAL = {
    "profile": "default",
    "roles": {"lead": "judgment", "dev": "pattern", "reviewer": "judgment"},
    "providers": {
        "max": {"api": "anthropic", "models": {"fable": "fable", "opus": "opus", "sonnet": "sonnet"}},
        "company": {"api": "anthropic", "base_url": "https://gw/claude", "key_env": "GW_KEY",
                    "models": {"opus": "claude-opus-x", "sonnet": "claude-sonnet-x"}},
        "company-codex": {"api": "openai", "base_url": "https://gw/codex", "key_env": "GW_KEY",
                          "codex_provider": "gw", "models": {"sol": "gpt-sol"}},
        "openrouter": {"api": "openai", "base_url": "https://or/api", "key_env": "OR_KEY",
                       "pi_provider": "openrouter",
                       "models": {"deepseek": "deepseek/v4", "jev": None, "sonnet": "anthropic/sonnet"}},
    },
    "model_guards": {"fable": {"roles": ["reviewer"], "tags": ["security"]}},
    "profiles": {
        "default": {"judgment": {"engine": "claude", "provider": "max", "model": "opus", "effort": "high"},
                    "pattern": {"engine": "claude", "provider": "max", "model": "sonnet", "effort": "medium"},
                    "fallback": {"fable": ["opus", "sonnet"]}},
        "fable": {"extends": "default",
                  "overrides": {"lead": {"engine": "claude", "provider": "max", "model": "fable", "effort": "high"}}},
        "all-fable": {"extends": "default",
                      "judgment": {"model": "fable"}, "fallback": {"fable": []}},
        "company": {"judgment": {"engine": "claude", "provider": "company", "model": "opus"},
                    "pattern": {"engine": "claude", "provider": "company", "model": "sonnet"},
                    "overrides": {"reviewer": {"engine": "codex", "provider": "company-codex", "model": "sol"}}},
        "ext": {"extends": "default",
                "overrides": {"dev": {"engine": "pi", "provider": "openrouter", "model": "deepseek"}}},
    },
}


class World:
    """A temp global roster.json, a project dir and a CODEX_HOME that declares provider `gw`."""

    def __init__(self, project: dict | None = None):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.global_path = base / "roster.json"
        self.global_path.write_text(json.dumps(GLOBAL))
        self.project = base / "proj"
        (self.project / "src" / "deep").mkdir(parents=True)
        if project is not None:
            (self.project / ".roster.json").write_text(json.dumps(project))
        codex_home = base / "codex"
        codex_home.mkdir()
        (codex_home / "config.toml").write_text('[model_providers.gw]\nname = "gw"\n')
        # machine-wide state (resources cards hold) stays in the temp dir too
        self.env = mock.patch.dict(os.environ, {"CODEX_HOME": str(codex_home), "XDG_STATE_HOME": str(base / "state")})
        self.env.start()

    def load(self, cwd: Path | None = None, profile: str | None = None):
        return config.load(cwd or self.project, profile, self.global_path)

    def close(self):
        self.env.stop()
        self.tmp.cleanup()


class ConfigTest(unittest.TestCase):
    def world(self, project=None) -> World:
        w = World(project)
        self.addCleanup(w.close)
        return w

    # merge order: roster.json < .roster.json < flags

    def test_profile_comes_from_global_then_project_then_flag(self):
        w = self.world()
        self.assertEqual(w.load().data["profile"], "default")
        w = self.world({"profile": "company"})
        self.assertEqual(w.load().data["profile"], "company")
        self.assertEqual(w.load(profile="ext").data["profile"], "ext")

    def test_a_mix_written_in_place_of_a_name_replaces_the_projects(self):
        w = self.world({"profile": {"plan": "fable", "work": "default", "review": "default"}})
        data = w.load().data
        self.assertEqual(data["profile"], "fable+default+default")
        self.assertEqual(config.resolve(data, "lead").model, "fable")
        data = w.load(profile={"plan": "default", "work": "ext", "review": "default"}).data
        self.assertEqual((data["profile"], config.resolve(data, "lead").model, config.resolve(data, "dev").engine),
                         ("default+ext+default", "opus", "pi"))

    def test_project_overrides_one_key_and_keeps_the_rest(self):
        w = self.world({"profiles": {"default": {"pattern": {"model": "opus"}}}})
        r = config.resolve(w.load().data, "dev")
        self.assertEqual((r.engine, r.provider, r.model, r.effort), ("claude", "max", "opus", "medium"))

    def test_flag_override_beats_project(self):
        w = self.world({"profiles": {"default": {"pattern": {"model": "opus"}}}})
        r = config.resolve(w.load().data, "dev", {"model": "sonnet", "effort": None})
        self.assertEqual((r.model, r.effort), ("sonnet", "medium"))

    def test_project_config_is_found_from_a_subdirectory(self):
        w = self.world({"profile": "company"})
        cfg = w.load(cwd=w.project / "src" / "deep")
        self.assertEqual(cfg.data["profile"], "company")
        self.assertEqual(cfg.project_root, w.project.resolve())

    def test_without_project_config_the_root_is_cwd(self):
        w = self.world()
        cfg = w.load()
        self.assertIsNone(cfg.project_file)
        self.assertEqual(cfg.project_root, w.project.resolve())

    # resolution

    def test_class_override_and_alias_mapping(self):
        data = self.world().load(profile="company").data
        dev = config.resolve(data, "dev")
        self.assertEqual((dev.engine, dev.provider, dev.model_id), ("claude", "company", "claude-sonnet-x"))
        rev = config.resolve(data, "reviewer")
        self.assertEqual((rev.engine, rev.provider, rev.model_id), ("codex", "company-codex", "gpt-sol"))
        self.assertEqual(rev.label, "codex/company-codex/sol")

    def test_extends_inherits_and_overrides(self):
        data = self.world().load(profile="ext").data
        self.assertEqual(config.resolve(data, "lead").label, "claude/max/opus:high")
        self.assertEqual(config.resolve(data, "dev").label, "pi/openrouter/deepseek:medium")

    def test_extends_cycle(self):
        w = self.world({"profiles": {"a": {"extends": "b"}, "b": {"extends": "a"}}, "profile": "a"})
        with self.assertRaisesRegex(ConfigError, "extends itself"):
            config.resolve(w.load().data, "dev")

    def test_unknown_names(self):
        data = self.world().load().data
        with self.assertRaisesRegex(ConfigError, "role 'qa' is not in roles"):
            config.resolve(data, "qa")
        with self.assertRaisesRegex(ConfigError, "profile 'nope' not found"):
            config.resolve(self.world().load(profile="nope").data, "dev")
        with self.assertRaisesRegex(ConfigError, "provider 'nope' not found"):
            config.resolve(data, "dev", {"provider": "nope"})
        with self.assertRaisesRegex(ConfigError, "model 'haiku' is not in provider 'max'"):
            config.resolve(data, "dev", {"model": "haiku"})

    def test_model_without_id(self):
        data = self.world().load().data
        with self.assertRaisesRegex(ConfigError, "'jev' on provider 'openrouter' has no id yet"):
            config.resolve(data, "dev", {"engine": "pi", "provider": "openrouter", "model": "jev"})

    # engine x provider

    def test_invalid_combinations_say_why(self):
        data = self.world().load().data
        cases = [
            ({"engine": "claude", "provider": "company-codex", "model": "sol"}, "engine claude needs a provider with api=anthropic"),
            ({"engine": "codex", "provider": "max", "model": "opus"}, "engine codex needs a provider with api=openai"),
            ({"engine": "pi", "provider": "max", "model": "opus"}, "engine pi needs a provider with pi_provider"),
            ({"engine": "http", "provider": "max", "model": "opus"}, "is a CLI login, not an API"),
            ({"engine": "cursor", "provider": "max", "model": "opus"}, "unknown engine 'cursor'"),
        ]
        for override, message in cases:
            with self.subTest(override=override), self.assertRaisesRegex(ConfigError, message):
                config.resolve(data, "dev", override)

    def test_codex_provider_must_be_declared_in_codex_config(self):
        w = self.world({"providers": {"company-codex": {"codex_provider": "elsewhere"}}})
        with self.assertRaisesRegex(ConfigError, r"'elsewhere' is not declared in .*config.toml"):
            config.resolve(w.load(profile="company").data, "reviewer")

    def test_valid_combinations(self):
        data = self.world().load().data
        for override in ({"engine": "claude", "provider": "max", "model": "opus"},
                         {"engine": "claude", "provider": "company", "model": "opus"},
                         {"engine": "codex", "provider": "company-codex", "model": "sol"},
                         {"engine": "pi", "provider": "openrouter", "model": "deepseek"},
                         {"engine": "http", "provider": "openrouter", "model": "deepseek"},
                         {"engine": "http", "provider": "company", "model": "opus"}):
            with self.subTest(override=override):
                config.resolve(data, "dev", override)

    # allow_providers

    def test_allow_providers_blocks_run_resolution(self):
        w = self.world({"profile": "company", "allow_providers": ["company"]})
        data = w.load().data
        self.assertEqual(config.resolve(data, "dev").provider, "company")
        with self.assertRaisesRegex(ConfigError, "'company-codex' is not in allow_providers"):
            config.resolve(data, "reviewer")

    def test_flags_cannot_bypass_allow_providers(self):
        w = self.world({"allow_providers": ["max"]})
        with self.assertRaisesRegex(ConfigError, "'openrouter' is not in allow_providers"):
            config.resolve(w.load(profile="ext").data, "dev")
        with self.assertRaisesRegex(ConfigError, "'company' is not in allow_providers"):
            config.resolve(w.load().data, "dev", {"provider": "company", "model": "sonnet"})

    def test_allow_providers_blocks_ask(self):
        w = self.world({"allow_providers": ["max"]})
        with self.assertRaisesRegex(ConfigError, "'openrouter' is not in allow_providers"):
            config.resolve_model(w.load().data, "deepseek")

    def test_empty_allow_list_blocks_everything(self):
        w = self.world({"allow_providers": []})
        with self.assertRaisesRegex(ConfigError, "'max' is not in allow_providers"):
            config.resolve(w.load().data, "dev")

    # ask: alias[@provider]

    def test_ask_alias_resolution(self):
        data = self.world().load().data
        self.assertEqual(config.resolve_model(data, "deepseek").model_id, "deepseek/v4")
        # opus is on max and company, but only company is callable over http
        self.assertEqual(config.resolve_model(data, "opus").provider, "company")
        with self.assertRaisesRegex(ConfigError, r"several providers \(company, openrouter\)"):
            config.resolve_model(data, "sonnet")
        self.assertEqual(config.resolve_model(data, "sonnet@openrouter").model_id, "anthropic/sonnet")
        with self.assertRaisesRegex(ConfigError, "is a CLI login"):
            config.resolve_model(data, "opus@max")
        with self.assertRaisesRegex(ConfigError, "not in the models of any provider"):
            config.resolve_model(data, "gpt-9")


def chain(r):
    return [r.label] + [f.label for f in r.fallbacks]


class GuardAndFallbackTest(unittest.TestCase):
    def setUp(self):
        self.w = World()
        self.addCleanup(self.w.close)
        self.data = self.w.load(profile="fable").data

    def test_fable_profile_puts_only_the_lead_on_fable(self):
        self.assertEqual(chain(config.resolve(self.data, "lead")),
                         ["claude/max/fable:high", "claude/max/opus:high", "claude/max/sonnet:high"])
        self.assertEqual(config.resolve(self.data, "reviewer").label, "claude/max/opus:high")
        self.assertEqual(config.resolve(self.data, "dev").label, "claude/max/sonnet:medium")

    def test_a_lite_run_seats_every_role_one_effort_lower_unless_the_user_named_one(self):
        lite = {**self.data, "lite": True}
        self.assertEqual(chain(config.resolve(lite, "lead")),
                         ["claude/max/fable:medium", "claude/max/opus:medium", "claude/max/sonnet:medium"])
        self.assertEqual(config.resolve(lite, "dev").label, "claude/max/sonnet:low")
        self.assertEqual(config.resolve(lite, "dev", {"effort": "high"}).label, "claude/max/sonnet:high")

    def test_security_card_is_not_routed_to_fable(self):
        lead = config.resolve(self.data, "lead", tags=["security"])
        self.assertEqual(chain(lead), ["claude/max/opus:high", "claude/max/sonnet:high"])
        self.assertEqual(lead.skipped, ["claude/max/fable: guarded for role 'lead' / tags ['security']"])

    def test_guarded_role_skips_fable_from_the_profile(self):
        data = config.deep_merge(self.data, {"profile": "default", "profiles": {"default": {
            "judgment": {"model": "fable"}}}})
        self.assertEqual(chain(config.resolve(data, "reviewer")), ["claude/max/opus:high", "claude/max/sonnet:high"])
        self.assertEqual(config.resolve(data, "lead").model, "fable")

    def test_explicit_model_flag_overrides_the_guard(self):
        reviewer = config.resolve(self.data, "reviewer", {"model": "fable"})
        self.assertEqual(chain(reviewer), ["claude/max/fable:high", "claude/max/opus:high", "claude/max/sonnet:high"])
        lead = config.resolve(self.data, "lead", {"model": "fable"}, tags=["security"])
        self.assertEqual(lead.model, "fable")

    def test_a_guard_can_name_who_takes_the_seat_instead(self):
        data = config.deep_merge(self.data, {"model_guards": {"fable": {"instead": {"model": "opus", "effort": "xhigh"}}}})
        lead = config.resolve(config.deep_merge(data, {"profile": "fable"}), "lead", tags=["security"])
        self.assertEqual(chain(lead), ["claude/max/opus:xhigh"])
        self.assertIn("claude/max/fable: guarded for role 'lead' / tags ['security']; opus:xhigh instead", lead.skipped)
        reviewer = config.resolve(config.deep_merge(data, {"profile": "all-fable"}), "reviewer")
        self.assertEqual(reviewer.label, "claude/max/opus:xhigh")
        self.assertEqual(config.resolve(config.deep_merge(data, {"profile": "fable"}), "lead").label,
                         "claude/max/fable:high")  # no security tag: the seat stays Fable
        self.assertEqual(config.resolve(data, "reviewer", {"model": "fable"}).label, "claude/max/fable:high")

    def test_a_project_guard_moves_a_docs_card_to_another_engine(self):
        data = config.deep_merge(self.data, {"profile": "ext", "model_guards": {"deepseek": {"tags": ["docs"],
            "instead": {"engine": "claude", "provider": "max", "model": "opus", "effort": "high"}}}})
        self.assertEqual(config.resolve(data, "dev", tags=["docs"]).label, "claude/max/opus:high")
        self.assertEqual(config.resolve(data, "dev").label, "pi/openrouter/deepseek:medium")
        self.assertIn("fable", data["model_guards"])  # the shared guards stay

    def test_guarded_without_fallback_says_how_to_override(self):
        data = self.w.load(profile="all-fable").data
        with self.assertRaisesRegex(ConfigError, "guarded for role 'reviewer'.*pass --model"):
            config.resolve(data, "reviewer")

    def test_next_fallback_walks_the_chain(self):
        second = config.resolve(self.data, "lead").next_fallback()
        self.assertEqual((second.label, second.model_id), ("claude/max/opus:high", "opus"))
        self.assertEqual([f.label for f in second.fallbacks], ["claude/max/sonnet:high"])
        self.assertIsNone(second.next_fallback().next_fallback())

    def test_a_step_can_move_to_another_engine_and_provider(self):
        w = World({"profiles": {"default": {"fallback": {
            "opus": ["sonnet", "claude/company/opus", "codex/company-codex/sol"]}}}})
        self.addCleanup(w.close)
        lead = config.resolve(w.load().data, "lead")
        self.assertEqual(chain(lead), ["claude/max/opus:high", "claude/max/sonnet:high",
                                       "claude/company/opus:high", "codex/company-codex/sol:high"])
        self.assertEqual(lead.fallbacks[1].model_id, "claude-opus-x")

    def test_steps_this_project_cannot_use_are_skipped_with_the_reason(self):
        w = World({"allow_providers": ["max"], "profiles": {"default": {"fallback": {
            "opus": ["sonnet", "claude/company/opus", "claude/company-codex/sol", "gpt-9"]}}}})
        self.addCleanup(w.close)
        lead = config.resolve(w.load().data, "lead")
        self.assertEqual(chain(lead), ["claude/max/opus:high", "claude/max/sonnet:high"])
        self.assertEqual(len(lead.skipped), 3)
        self.assertIn("claude/company/opus: provider 'company' is not in allow_providers", lead.skipped[0])
        self.assertIn("engine claude needs a provider with api=anthropic", lead.skipped[1])
        self.assertIn("model 'gpt-9' is not in provider 'max'", lead.skipped[2])

    def test_the_first_step_still_fails_loudly(self):
        w = World({"allow_providers": ["company"]})
        self.addCleanup(w.close)
        with self.assertRaisesRegex(ConfigError, "'max' is not in allow_providers"):
            config.resolve(w.load().data, "lead")


class ChainTest(unittest.TestCase):
    """`profile` as a list: what you have, main first; backups run when the main one cannot."""

    def world(self, project: dict) -> World:
        w = World(project)
        self.addCleanup(w.close)
        return w

    def test_backup_profiles_join_the_end_of_the_fallback_chain(self):
        data = self.world({"profile": ["fable", "company"]}).load().data
        lead = config.resolve(data, "lead")
        self.assertEqual(chain(lead), ["claude/max/fable:high", "claude/max/opus:high",
                                       "claude/max/sonnet:high", "claude/company/opus"])
        self.assertEqual([f.profile for f in lead.fallbacks], ["fable", "fable", "company"])
        self.assertEqual(chain(config.resolve(data, "reviewer"))[-1], "codex/company-codex/sol")

    def test_a_backup_this_project_cannot_use_is_skipped(self):
        data = self.world({"profile": ["default", "company"], "allow_providers": ["max"]}).load().data
        lead = config.resolve(data, "lead")
        self.assertEqual(chain(lead), ["claude/max/opus:high"])
        self.assertIn("profile company: provider 'company' is not in allow_providers", lead.skipped[0])

    def test_flags_apply_to_the_main_profile_only(self):
        data = self.world({"profile": ["default", "company"]}).load().data
        self.assertEqual(chain(config.resolve(data, "dev", {"effort": "low"})),
                         ["claude/max/sonnet:low", "claude/company/sonnet"])

    def test_each_profile_seats_the_role_its_own_way(self):
        data = self.world({"profile": ["default", "company"], "profiles": {
            "default": {"tiers": {"junior": {"model": "sonnet", "effort": "low"},
                                  "senior": {"model": "opus", "effort": "xhigh"}}},
            "company": {"tiers": {"senior": {"model": "opus", "effort": "high"}}}}}).load().data
        self.assertEqual(chain(config.resolve(data, "dev", seat=("tiers", "senior"))),
                         ["claude/max/opus:xhigh", "claude/company/opus:high"])
        # a seat the backup does not have: the backup's own default for the role
        self.assertEqual(chain(config.resolve(data, "dev", seat=("tiers", "junior"))),
                         ["claude/max/sonnet:low", "claude/company/sonnet"])

    def test_a_profile_flag_replaces_the_whole_chain(self):
        data = self.world({"profile": ["default", "company"]}).load(profile="company").data
        self.assertEqual(config.chain(data), ["company"])
        self.assertEqual(chain(config.resolve(data, "lead")), ["claude/company/opus"])

    def test_a_project_can_set_sandbox_for_every_profile(self):
        data = self.world({"profile": ["default", "company"], "sandbox": False}).load().data
        dev = config.resolve(data, "dev")
        self.assertEqual((dev.sandbox, dev.fallbacks[0].sandbox), (False, False))


class SectionTest(unittest.TestCase):
    def test_a_profile_overrides_top_level_tiers_and_review_seats(self):
        data = {"profile": "api",
                "tiers": {"junior": {"engine": "claude", "provider": "max", "model": "haiku"},
                          "mid": {"engine": "claude", "provider": "max", "model": "sonnet"}},
                "review": {"pattern": {"engine": "claude", "provider": "max", "model": "sonnet"}, "borderline": [0.4, 0.6]},
                "profiles": {"default": {}, "api": {"extends": "default", "tiers": {"junior": {"provider": "direct"}},
                                                    "review": {"pattern": {"provider": "direct"}}}}}
        tiers = config.section(data, "tiers")
        self.assertEqual(tiers["junior"], {"engine": "claude", "provider": "direct", "model": "haiku"})
        self.assertEqual(tiers["mid"]["provider"], "max")
        review = config.section(data, "review")
        self.assertEqual((review["pattern"]["provider"], review["borderline"]), ("direct", [0.4, 0.6]))
        self.assertEqual(config.section({**data, "profile": "default"}, "tiers")["junior"]["provider"], "max")


class ShippedConfigTest(unittest.TestCase):
    """roster.json in the repo resolves for every role in every profile."""

    def test_every_role_resolves(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "config.toml").write_text("")
            with mock.patch.dict(os.environ, {"CODEX_HOME": tmp}):
                data = config.read_json(config.GLOBAL_CONFIG)
                for profile in data["profiles"]:
                    one = config.deep_merge(data, {"profile": profile})
                    for role in data["roles"]:
                        with self.subTest(profile=profile, role=role):
                            config.resolve(one, role)
                    seats = [(r, ("tiers", t)) for r in data["staffing"]["roles"] for t in config.section(one, "tiers")]
                    seats += [("reviewer", ("review", k)) for k in ("judgment", "pattern", "security")]
                    seats += [("advisor", ("review", "plan"))]
                    for role, seat in seats:
                        with self.subTest(profile=profile, role=role, seat=seat):
                            config.resolve(one, role, seat=seat)

    def test_codex_sub_seats_terra_where_claude_sub_seats_sonnet(self):
        data = config.deep_merge(config.read_json(config.GLOBAL_CONFIG), {"profile": "codex-sub"})
        self.assertEqual(config.resolve(data, "dev", seat=("tiers", "mid")).label, "codex/codex-sub/terra:high")
        self.assertEqual(config.resolve(data, "tester").label, "codex/codex-sub/terra:high")
        self.assertEqual(config.resolve(data, "reviewer", seat=("review", "pattern")).label,
                         "codex/codex-sub/terra:high")
        self.assertEqual(config.resolve(data, "reviewer", seat=("review", "judgment")).label,
                         "codex/codex-sub/sol:high")
        self.assertEqual([f.model for f in config.resolve(data, "dev", seat=("tiers", "senior")).fallbacks],
                         ["terra", "luna"])

    def test_claude_agy_plans_reviews_and_takes_the_expert_tier_on_claude_and_builds_on_agy(self):
        # a per-role override alone loses to the tier staffing picks: the profile sets the tiers too
        data = config.deep_merge(config.read_json(config.GLOBAL_CONFIG), {"profile": "claude-agy"})
        for role, seat in (("lead", None), ("advisor", ("review", "plan")), ("reviewer", ("review", "judgment"))):
            with self.subTest(role=role):
                self.assertEqual(config.resolve(data, role, seat=seat).engine, "claude")
        for role, seat in (("dev", None), ("tester", None), *(("dev", ("tiers", t)) for t in
                           ("junior", "mid", "senior", "staff"))):
            with self.subTest(role=role, seat=seat):
                self.assertEqual(config.resolve(data, role, seat=seat).engine, "agy")
        expert = config.resolve(data, "dev", seat=("tiers", "expert"))
        self.assertEqual([expert.label] + [f.label for f in expert.fallbacks],
                         ["claude/claude-sub/fable:high", "claude/claude-sub/opus:high", "claude/claude-sub/sonnet:high"])
        self.assertEqual(config.section(data, "tiers")["expert"]["model"], "fable")  # what staffing and doctor list
        # a docs card is written on Claude at its tier (agy's docs drifted from the code, 2026-12-10); its review stays
        self.assertEqual(config.resolve(data, "dev", tags=["docs"], seat=("tiers", "mid")).label, "claude/claude-sub/sonnet:high")
        self.assertEqual(config.resolve(data, "dev", tags=["docs"], seat=("tiers", "senior")).label, "claude/claude-sub/opus:high")
        self.assertEqual(config.resolve(data, "dev", tags=["api"], seat=("tiers", "mid")).engine, "agy")
        self.assertEqual(config.resolve(data, "reviewer", tags=["docs"], seat=("review", "judgment")).label,
                         "claude/claude-sub/opus:high")

    def test_a_mix_seats_each_part_of_a_run_on_its_own_profile(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "config.toml").write_text("")
            with mock.patch.dict(os.environ, {"CODEX_HOME": tmp}):
                shipped = config.read_json(config.GLOBAL_CONFIG)
                data = config._name_mixes({**shipped, "profile": {"plan": "codex-sub", "work": "agy", "review": "codex-sub"}})
                self.assertEqual(data["profile"], "codex-sub+agy+codex-sub")
                label = lambda role, seat=None, d=data: config.resolve(d, role, seat=seat).label
                self.assertEqual(label("lead"), "codex/codex-sub/sol:high")
                self.assertEqual(label("advisor", ("review", "plan")), "codex/codex-sub/astra:high")
                self.assertEqual(label("dev", ("tiers", "staff")), "agy/agy/neon:xhigh")
                self.assertEqual(label("tester"), "agy/agy/hydrogen:high")
                self.assertEqual(label("reviewer", ("review", "final")), "codex/codex-sub/astra:xhigh")
                self.assertEqual(list(config.section(data, "tiers")), ["junior", "mid", "senior", "staff", "expert"])
                # each seat keeps its own profile's fallbacks; lite lowers the mix like any profile
                self.assertEqual([f.label for f in config.resolve(data, "lead").fallbacks],
                                 ["codex/codex-sub/terra:high", "codex/codex-sub/luna:high"])
                self.assertEqual(label("lead", d={**data, "lite": True}), "codex/codex-sub/sol:medium")

    def test_a_profile_can_take_its_parents_seats_through_another_provider(self):
        shipped = config.read_json(config.GLOBAL_CONFIG)
        data = config.deep_merge(shipped, {
            "providers": {"or": {"api": "anthropic", "base_url": "https://or.example/api", "key_env": "OR_KEY",
                                 "models": {"big": "vendor/big", "small": "vendor/small"}}},
            "profiles": {"or-claude": {"extends": "claude-sub", "provider": "or",
                                       "models": {"fable": "big", "opus": "big", "sonnet": "small", "haiku": "small"}}},
            "profile": "or-claude"})
        resolved = lambda role, seat=None: config.resolve(data, role, seat=seat)
        self.assertEqual(resolved("lead").label, "claude/or/big:high")
        self.assertEqual([f.label for f in resolved("lead").fallbacks], ["claude/or/small:high"])
        self.assertEqual(resolved("dev", ("tiers", "junior")).label, "claude/or/small:medium")
        self.assertEqual(resolved("reviewer", ("review", "final")).label, "claude/or/big:xhigh")
        self.assertEqual(resolved("dev", ("tiers", "expert")).model_id, "vendor/big")
        self.assertIsNone(resolved("lead").price)
        data["prices"] = {"or/big": {"input": 1.0, "output": 2.0}}
        self.assertEqual(resolved("lead").price, {"input": 1.0, "output": 2.0})  # a seat carries its price
        self.assertIsNone(resolved("dev", ("tiers", "junior")).price)
        # the tiers and review seats moved too, not only the judgment and pattern entries
        self.assertEqual({t["provider"] for t in config.section(data, "tiers").values()}, {"or"})

    def test_a_mix_names_a_plain_profile_for_every_part(self):
        shipped = config.read_json(config.GLOBAL_CONFIG)
        half = config._name_mixes({**shipped, "profile": {"plan": "claude-sub", "review": "claude-sub"}})
        with self.assertRaisesRegex(config.ConfigError, "is a mix without 'work'"):
            config.resolve(half, "dev")
        nested = config._name_mixes({**shipped, "profile": {"plan": "claude-agy", "work": "agy", "review": "agy"}})
        with self.assertRaisesRegex(config.ConfigError, "'plan' names 'claude-agy', another mix"):
            config.resolve(nested, "lead")

    def test_agy_reviews_on_neon_and_no_gemini_seat_falls_back_inside_one_quota(self):
        # the Gemini models of one Antigravity login share one quota: a fallback among them runs out too
        data = config.deep_merge(config.read_json(config.GLOBAL_CONFIG), {"profile": "agy"})
        for level in ("judgment", "pattern", "security", "plan", "final"):
            with self.subTest(level=level):
                r = config.resolve(data, "reviewer", seat=("review", level))
                effort = "xhigh" if level in ("security", "final") else "high"  # as Opus: xhigh where it matters most
                self.assertEqual((r.label, r.model_id, r.fallbacks), (f"agy/agy/neon:{effort}", "gemini-4-neon", []))
        r = config.resolve(data, "dev", seat=("tiers", "mid"))
        self.assertEqual((r.label, r.fallbacks), ("agy/agy/hydrogen:high", []))


if __name__ == "__main__":
    unittest.main()
