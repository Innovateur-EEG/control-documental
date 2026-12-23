"""Offline template scope contract and synthetic acceptance policy; no app or database imports."""
import re

SCOPES = {"persona", "participacion", "relacion", "proyecto", "documento", "sistema"}
KEY = re.compile(r"^[^\W\d]\w*$")
META = {"scope", "alias_of", "profiles", "relation_selector"}
TYPE_OPTIONS = {"Opciones", "Selección única", "Selección múltiple"}
RESERVED = {"nombre", "rfc"}


def reconcile(dictionary):
    """Return rule issues by key; never infer scope, aliases or rule ownership."""
    issues = {}
    edges = {}

    def issue(key, message):
        issues.setdefault(key, []).append(message)

    for key, entries in dictionary.items():
        if len(entries) != 1:
            issue(key, "divergent_dictionary_entries")
            continue
        row = entries[0]
        scope = row.get("scope")
        alias = row.get("alias_of")
        profiles = row.get("profiles")
        selector = row.get("relation_selector")
        if scope is not None and (not isinstance(scope, str) or scope not in SCOPES):
            issue(key, "invalid_scope")
        if profiles is not None and (not isinstance(profiles, list) or any(
                not isinstance(label, str) or not label.strip() for label in profiles
        ) or len(set(profiles)) != len(profiles)):
            issue(key, "invalid_profiles")
        if selector is not None and (scope != "relacion" or not isinstance(selector, str) or not selector.strip()):
            issue(key, "invalid_relation_selector")
        if scope == "relacion" and not selector:
            issue(key, "missing_relation_selector")
        if scope == "sistema" and key not in RESERVED and alias is None:
            issue(key, "unknown_system_source")
        if alias is not None:
            target = dictionary.get(alias, []) if isinstance(alias, str) else []
            if key in RESERVED or not isinstance(alias, str) or not KEY.fullmatch(alias) or alias == key or (
                    alias not in RESERVED and len(target) != 1):
                issue(key, "invalid_alias_target")
            elif target and target[0].get("alias_of") is not None:
                issue(key, "alias_chain_not_supported")
            else:
                target_scope = "sistema" if alias in RESERVED else target[0].get("scope")
                target_def = (target[0].get("desired") or target[0].get("current")) if target else None
                if scope is None or scope != target_scope:
                    issue(key, "alias_scope_conflict")
                if alias not in RESERVED and (not isinstance(target_def, dict) or not target_def.get("tipo_input")):
                    issue(key, "alias_target_definition_missing")
            if row.get("current") is not None or row.get("desired") is not None:
                issue(key, "alias_collides_with_field_definition")
        for snapshot in ("current", "desired"):
            record = row.get(snapshot)
            if not isinstance(record, dict):
                continue
            roles = record.get("roles_aplica", [])
            if not isinstance(roles, list) or any(not isinstance(role, str) or not role.strip() for role in roles):
                issue(key, "invalid_roles")
            config = record.get("configuracion_json", {})
            if not isinstance(config, dict):
                issue(key, "invalid_config_json")
                continue
            for k in ("section", "tab"):
                if k in config and (not isinstance(config[k], str) or not config[k].strip()):
                    issue(key, "invalid_" + k)
            if "required" in config and not isinstance(config["required"], bool):
                issue(key, "invalid_required")
            for rule, ref_name in (("visible_if", "field"), ("options_map", "depends_on")):
                if rule not in config:
                    continue
                rule_value = config[rule]
                ref = rule_value.get(ref_name) if isinstance(rule_value, dict) else None
                if not isinstance(ref, str) or not KEY.fullmatch(ref):
                    issue(key, "invalid_" + rule)
                    continue
                if rule == "visible_if" and ("equals" not in rule_value or not isinstance(
                        rule_value["equals"], (str, bool, int, float, type(None)))):
                    issue(key, "invalid_visible_if_value")
                if rule == "options_map":
                    options = rule_value.get("map")
                    if record.get("tipo_input") not in TYPE_OPTIONS or not isinstance(options, dict) or any(
                            not isinstance(items, list) or any(
                                not isinstance(item, (str, int, float)) for item in items
                            ) for items in options.values()
                    ):
                        issue(key, "invalid_options_map")
                if ref not in dictionary and ref not in RESERVED:
                    issue(key, "missing_dependency:" + ref)
                elif ref in dictionary and len(dictionary[ref]) != 1:
                    issue(key, "ambiguous_dependency:" + ref)
                else:
                    if ref in dictionary and dictionary[ref][0].get("alias_of") is not None:
                        issue(key, "dependency_requires_canonical_key:" + ref)
                    # Authoring target graph. Inspect both snapshots, but do not combine
                    # superseded and proposed edges into a false cycle.
                    if snapshot == "desired" or row.get("desired") is None:
                        edges.setdefault(key, set()).add(ref)

    # Iterative tri-color DFS avoids recursion limits on operator-supplied dictionaries.
    color, active, positions = {}, [], {}
    for key in sorted(edges):
        if color.get(key):
            continue
        pending = [(key, iter(sorted(edges.get(key, ()))))]
        color[key] = 1
        positions[key] = len(active)
        active.append(key)
        while pending:
            node, neighbors = pending[-1]
            ref = next(neighbors, None)
            if ref is None:
                color[node] = 2
                del positions[node]
                active.pop()
                pending.pop()
            elif color.get(ref) == 1:
                for member in active[positions[ref]:]:
                    issue(member, "dependency_cycle")
            elif not color.get(ref):
                color[ref] = 1
                positions[ref] = len(active)
                active.append(ref)
                pending.append((ref, iter(sorted(edges.get(ref, ())))))
    return {key: sorted(set(messages)) for key, messages in sorted(issues.items())}


class SyntheticCapture:
    """Reference acceptance model only; not production auth, persistence or uploads."""

    def __init__(self, logins, participations, projects, relations, profiles, fields):
        self.logins = logins
        self.participations = participations
        self.projects = projects
        self.relations = relations
        self.profiles = profiles
        self.fields = fields
        self.values = {}
        self.assets = set()

    def _gate(self, login, participation, key, edit):
        actor = self.logins.get(login, {})
        access = actor.get(participation)
        if access not in ("read", "edit") or (edit and access != "edit"):
            raise PermissionError("not assigned to requested participation/action")
        row = self.participations[participation]
        roles = self.fields[key].get("roles", ())
        allowed = set().union(*(self.profiles[p] for p in row["profiles"]))
        if key not in allowed or (roles and row["role"] not in roles):
            raise PermissionError("outside active role/profile")
        return row

    def _address(self, login, participation, key, relation, edit):
        row = self._gate(login, participation, key, edit)
        scope = self.fields[key]["scope"]
        if scope == "sistema":
            if edit:
                raise PermissionError("system field is read-only")
            return scope, participation, key
        elif scope == "relacion":
            if relation is None or self.relations.get(relation, {}).get("owner") != participation:
                raise PermissionError("explicit, matching relation required")
            owner = relation
        elif scope == "persona":
            owner = row["persona"]
        elif scope == "proyecto":
            if row["project"] not in self.projects:
                raise ValueError("unknown project")
            owner = row["project"]
        else:
            if scope not in ("participacion", "documento"):
                raise ValueError("unknown scope")
            owner = participation
        return scope, owner, key

    def capture(self, login, participation, key, value, relation=None):
        address = self._address(login, participation, key, relation, True)
        if address[0] == "documento":
            raise ValueError("use document/evidence operation")
        self.values[address] = value

    def get(self, login, participation, key, relation=None):
        return self.values.get(self._address(login, participation, key, relation, False))

    def attach(self, login, participation, key, kind, token):
        address = self._address(login, participation, key, None, True)
        if address[0] != "documento" or kind not in ("document", "evidence"):
            raise ValueError("wrong asset field or kind")
        self.assets.add((address, kind, token))
