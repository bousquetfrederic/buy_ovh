"""Typed configuration objects.

Before this module the four entry-point scripts carried a MAIN_DEFAULTS
dict and a loadConfigMain helper that mutated globals(). That pattern
made adding a new flag a multi-place edit and made refetch impossible to
unit-test without monkey-patching a module.

Two dataclasses cover the current scripts:

- BuyOvhConfig: everything buy_ovh / the interactive UI reads, plus the
  few flags the UI mutates at runtime (show*, fakeBuy, addVAT,
  months). conf.yaml is the single source of truth — toggles made in
  the UI live for the session only and are never persisted.
- MonitorConfig: what monitor_ovh's loop reads, including the email and
  autoBuy blocks. No UI state.

Both are plain mutable dataclasses: the UI mutates the buy_ovh instance
directly, and monitor_ovh mutates autoBuy rules in place across cycles.
"""
from dataclasses import dataclass, field, fields
from typing import Any

import copy
import sys

__all__ = ['BuyOvhConfig', 'MonitorConfig',
           'KNOWN_YAML_KEYS', 'warn_unknown_keys']


def _assign_from_yaml(instance, cf: dict, yaml_aliases: dict,
                      skip: frozenset = frozenset()) -> None:
    """Copy values from `cf` onto dataclass `instance` for every field
    present in the YAML (under its own name or its alias). Fields named
    in `skip` are never populated from YAML — used for ephemeral
    session state that should not be surprised by a stray conf entry."""
    for f in fields(instance):
        if f.name in skip:
            continue
        yaml_key = yaml_aliases.get(f.name, f.name)
        if yaml_key in cf:
            setattr(instance, f.name, cf[yaml_key])


@dataclass
class BuyOvhConfig:
    """Everything buy_ovh and the interactive UI read. All fields come
    from conf.yaml (or their defaults); UI toggles are session-only."""
    # --- API / catalog ---
    APIEndpoint: str = 'ovh-eu'
    ovhSubsidiary: str = 'FR'
    acceptable_dc: list = field(default_factory=list)

    # --- Cart ---
    fakeBuy: bool = True
    months: int = 1
    addVAT: bool = False

    # --- Catalog filters (conf-level) ---
    filterName: str = ''
    filterDisk: str = ''
    filterMemory: str = ''
    maxPrice: float = 0

    # --- UI-level column toggles (session-only; from conf or default) ---
    showBandwidth: bool = True
    showCpu: bool = True
    showFee: bool = False
    showFqn: bool = False
    showPrice: bool = True
    showTotalPrice: bool = False
    showUnavailable: bool = True
    showUnknown: bool = True

    # --- Sort (session-only; from conf or default) ---
    # Column key to order the list by ('' = build_list's own planCode
    # order). Validated against m.catalog.COLUMN_KEYS by the entry point,
    # not here, so this module stays free of a catalog import.
    sortKey: str = ''
    sortReverse: bool = False

    # --- Ephemeral session state (not persisted, not from YAML) ---
    # Manual "ignore the conf catalog filters" override, toggled from the
    # interactive UI: the fetch returns the whole catalog. The per-column
    # filters below still apply on top of it.
    # Intentionally not mirrored: never persisted, never read from conf,
    # always starts False.
    showAll: bool = False
    # Per-column regex filters owned by the interactive UI. Mutated in
    # place across refetches so a config reload doesn't clobber them.
    columnFilters: dict = field(default_factory=dict)
    # Currency of the last fetched catalog; drives the price header.
    currency: str = 'EUR'

    _YAML_ALIASES = {'acceptable_dc': 'datacenters'}
    # Session-only fields — intentionally untouched by conf.yaml so a
    # user can't accidentally pin them there.
    _EPHEMERAL = frozenset({'showAll', 'columnFilters', 'currency'})

    @classmethod
    def from_yaml(cls, cf: dict) -> 'BuyOvhConfig':
        inst = cls()
        _assign_from_yaml(inst, cf, cls._YAML_ALIASES, cls._EPHEMERAL)
        return inst


@dataclass
class MonitorConfig:
    """What monitor_ovh's loop reads. No UI, so no show* toggles."""
    # --- API / catalog ---
    APIEndpoint: str = 'ovh-eu'
    ovhSubsidiary: str = 'FR'
    acceptable_dc: list = field(default_factory=list)

    # --- Cart ---
    fakeBuy: bool = True
    months: int = 1
    addVAT: bool = False

    # --- Catalog filters ---
    filterName: str = ''
    filterDisk: str = ''
    filterMemory: str = ''
    maxPrice: float = 0

    # --- Loop cadence ---
    sleepsecs: int = 60

    # --- Display toggles used by the catalog builder ---
    showBandwidth: bool = True

    # --- Email gating ---
    email_on: bool = False
    email_at_startup: bool = False
    email_auto_buy: bool = False
    email_added_removed: bool = False
    email_availability_monitor: str = ''
    email_availability_monitor_vps: str = ''
    email_catalog_monitor: bool = False
    email_vps_catalog_monitor: bool = False
    email_exception: bool = False

    # --- Autobuy rules (list of dicts; num decremented in place per match) ---
    autoBuy: list = field(default_factory=list)

    _YAML_ALIASES = {'acceptable_dc': 'datacenters',
                     'autoBuy': 'auto_buy'}

    @classmethod
    def from_yaml(cls, cf: dict) -> 'MonitorConfig':
        inst = cls()
        _assign_from_yaml(inst, cf, cls._YAML_ALIASES)
        # email_* flags are only honored when email_on is set — otherwise
        # keep their defaults so accidentally leaving flags in conf.yaml
        # under email_on:false is a no-op.
        if not inst.email_on:
            defaults = cls()
            for f in fields(cls):
                if f.name.startswith('email_') and f.name != 'email_on':
                    setattr(inst, f.name, getattr(defaults, f.name))
        # auto_buy rules are mutated in place across cycles (num--), so
        # copy each one to avoid poisoning the YAML dict.
        inst.autoBuy = [_normalize_auto_buy_rule(r) for r in inst.autoBuy]
        return inst


# Optional auto_buy rule keys and what a missing one means: no price cap,
# buy now rather than invoice, don't buy on unknown availability.
_AUTO_BUY_DEFAULTS = {'max_price': 0, 'invoice': False, 'unknown': False}
_AUTO_BUY_REQUIRED = ('regex', 'num')


def _normalize_auto_buy_rule(rule) -> dict:
    """Return a deep copy of `rule` with the optional keys filled in.
    Exits if a required key is missing: a rule without a regex or a count
    can't be guessed safely when it spends money."""
    if not isinstance(rule, dict):
        sys.exit(f"auto_buy: each rule must be a mapping, got {rule!r}")
    missing = [k for k in _AUTO_BUY_REQUIRED if k not in rule]
    if missing:
        sys.exit(f"auto_buy: rule {rule!r} is missing required key(s): "
                 + ", ".join(missing))
    return {**_AUTO_BUY_DEFAULTS, **copy.deepcopy(rule)}


# Keys consumed directly by entry points / helpers without going through a
# dataclass (API credentials, logging, email server settings). Listed here
# so the unknown-key check below doesn't flag them.
_DIRECT_YAML_KEYS = frozenset({
    'APIKey', 'APISecret', 'APIConsumerKey',
    'logFile', 'logLevel',
    'email_server_port', 'email_server_name', 'email_server_login',
    'email_server_password', 'email_sender', 'email_receiver',
})


def _known_yaml_keys() -> frozenset:
    """Every key any tool understands: both dataclasses' fields, their YAML
    aliases, and the keys consumed directly by helpers/entry points. The
    conf.yaml is shared across all tools, so validation is against the
    union -- a key used only by monitor_ovh is still 'known' to buy_ovh."""
    keys = set(_DIRECT_YAML_KEYS)
    for cls in (BuyOvhConfig, MonitorConfig):
        keys.update(f.name for f in fields(cls))
        keys.update(cls._YAML_ALIASES.values())
        # An aliased field's own name is never a valid YAML key
        # (datacenters, not acceptable_dc) -- drop it so that typo is caught.
        keys.difference_update(cls._YAML_ALIASES.keys())
    return frozenset(keys)


KNOWN_YAML_KEYS = _known_yaml_keys()


def warn_unknown_keys(cf: dict) -> list:
    """Warn (stderr) about any conf key no tool recognizes, and return the
    sorted list of unknown keys. Catches typos (showFees -> showFee) and
    stale keys that were removed from the code but left in conf.yaml.
    Runs before logging is configured, so it prints rather than logs."""
    unknown = sorted(set(cf) - KNOWN_YAML_KEYS)
    if unknown:
        print("Warning: ignoring unrecognized config key(s): "
              + ", ".join(unknown), file=sys.stderr)
    return unknown
