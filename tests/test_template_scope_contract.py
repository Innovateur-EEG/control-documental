import unittest
from scripts.template_scope_contract import SyntheticCapture, reconcile

class TestScopeContract(unittest.TestCase):
    def test_alias_collision_and_condition_graph(self):
        def row(scope, field):
            return [{"scope":scope,"desired":{"configuracion_json":{"visible_if":{"field":field,"equals":"x"}}}}]
        bad = reconcile({"a":row("persona","b"),"b":row("proyecto","a"),
                         "c":row("unknown","missing"),
                         "d":[{"scope":"persona","alias_of":"nombre","desired":{}}],
                         "e":[{"scope":"relacion"}]})
        self.assertIn("dependency_cycle",bad["a"])
        self.assertIn("dependency_cycle",bad["b"])
        self.assertIn("missing_dependency:missing",bad["c"])
        self.assertIn("invalid_scope",bad["c"])
        self.assertIn("alias_collides_with_field_definition",bad["d"])
        self.assertIn("missing_relation_selector",bad["e"])
        self.assertEqual({},reconcile({"legal_name":[{"scope":"sistema","alias_of":"nombre"}]}))

    def test_fictitious_trust_capture_context_and_gates(self):
        def part(persona,project,role,profile):
            return {"persona":persona,"project":project,"role":role,"profiles":["base",profile]}
        case = SyntheticCapture(
            {"gestor":{"a":"edit","b":"edit","m":"edit"},"lector":{"a":"read"},"externo":{}},
            {"a":part("PF1","X","comite","comite"),"b":part("PF1","Y","apoderado","poder"),
             "m":part("PM1","Y","fideicomitente","empresa")},
            {"X","Y"},{"rep":{"owner":"b","target":"m"}},
            {"base":{"persona","porcentaje","codigo","identificacion"},
             "comite":{"miembro"},"poder":{"poder"},"empresa":{"acta"}},
            {"persona":{"scope":"persona"},"porcentaje":{"scope":"participacion"},
             "codigo":{"scope":"proyecto"},"identificacion":{"scope":"documento"},
             "miembro":{"scope":"participacion","roles":["comite"]},
             "poder":{"scope":"relacion","roles":["apoderado"]},
             "acta":{"scope":"documento","roles":["fideicomitente"]}})
        case.capture("gestor","a","persona","PF-DEMO")
        self.assertEqual("PF-DEMO",case.get("gestor","b","persona"))
        self.assertIsNone(case.get("gestor","m","persona"))
        for key,value in (("a",25),("b",75)):
            case.capture("gestor",key,"porcentaje",value)
        self.assertEqual([25,75],[case.get("gestor",key,"porcentaje") for key in ("a","b")])
        case.capture("gestor","a","miembro",True)
        case.capture("gestor","b","poder","PODER-FICTICIO","rep")
        self.assertEqual("PODER-FICTICIO",case.get("gestor","b","poder","rep"))
        case.capture("gestor","b","codigo","Y-DEMO")
        self.assertEqual("Y-DEMO",case.get("gestor","m","codigo"))
        self.assertIsNone(case.get("gestor","a","codigo"))
        case.attach("gestor","m","acta","document","ART-1")
        case.attach("gestor","a","identificacion","evidence","ART-2")
        for action in (
            lambda:case.get("externo","a","persona"),
            lambda:case.capture("lector","a","persona","x"),
            lambda:case.attach("lector","a","identificacion","evidence","x"),
            lambda:case.attach("gestor","a","acta","document","x"),
            lambda:case.capture("gestor","b","miembro",False),
            lambda:case.capture("gestor","b","poder","x"),
        ):
            with self.assertRaises(PermissionError):
                action()
        self.assertEqual(2,len(case.assets))
