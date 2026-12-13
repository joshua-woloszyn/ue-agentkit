"""Fake `unreal` module for the integration suite: just enough for uak's graph self-test script.
UAK_FAKE_GRAPH=missing hides AgentKitGraphLibrary; UAK_FAKE_GRAPH=nomove makes set_node_positions a no-op;
UAK_FAKE_GRAPH=old removes the 5.2 screenshot functions (a plugin compiled from 5.1 sources); UAK_FAKE_GRAPH=pie
pretends Play In Editor runs. Like the real plugin, set_node_positions snaps to the 16-unit grid."""
import json
import os

_MODE = os.environ.get("UAK_FAKE_GRAPH", "")


class _Lib(object):
    def __init__(self):
        self.nodes = [{"guid": "g1", "x": 0, "y": 0}, {"guid": "g2", "x": 0, "y": 200}, {"guid": "g3", "x": 0, "y": 400}]

    def _ok(self, **kw):
        kw["ok"] = True
        return json.dumps(kw)

    def list_graphs(self, bp):
        return self._ok(graphs=[{"name": "EventGraph", "kind": "ubergraph", "nodes": len(self.nodes)}])

    def list_nodes(self, bp, graph):
        return self._ok(nodes=self.nodes)

    def add_comment(self, bp, graph, text, x, y, w, h, color):
        self.nodes.append({"guid": "c%d" % len(self.nodes), "x": x, "y": y})
        return self._ok()

    def export_graph_text(self, bp, graph, guids):
        return self._ok(text="Begin Object Class=/Script/UnrealEd.EdGraphNode_Comment Name=\"C\"\nEnd Object\n")

    def import_graph_text(self, bp, graph, text, dx, dy):
        node = {"guid": "i%d" % len(self.nodes), "x": dx, "y": dy}
        self.nodes.append(node)
        return self._ok(nodes=[node])

    def delete_nodes(self, bp, graph, guids):
        self.nodes = [n for n in self.nodes if n["guid"] not in guids]
        return self._ok()

    def add_comment_around_nodes(self, bp, graph, guids, text, color, padding):
        return self._ok()

    def arrange_graph(self, bp, graph, cols, rows):
        return self._ok()

    def set_node_positions(self, bp, graph, positions):
        if _MODE != "nomove":
            for item in json.loads(positions):
                for n in self.nodes:
                    if n["guid"] == item["guid"]:
                        n["x"], n["y"] = 16 * int(round(item["x"] / 16.0)), 16 * int(round(item["y"] / 16.0))
        return self._ok()

    def set_variable_replication(self, bp, name, mode, notify):
        return self._ok()

    def set_custom_event_net_mode(self, bp, name, mode, reliable):
        return self._ok(event=name, mode=mode, reliable=reliable)

    def focus_graph(self, bp, graph, zoom=False):
        return self._ok()

    def screenshot_graph(self, bp, graph, path, zoom):
        return self._ok(path=path)

    def compile_blueprint(self, bp):
        return self._ok(errors=[], warnings=[], num_errors=0, num_warnings=0)


if _MODE == "old":
    del _Lib.focus_graph, _Lib.screenshot_graph
if _MODE != "missing":
    AgentKitGraphLibrary = _Lib()


class Actor(object):
    pass


class Blueprint(object):
    def get_path_name(self):
        return "/Game/Developers/test/AgentKitSelfTest/BP.BP"


class BlueprintFactory(object):
    def set_editor_property(self, name, value):
        pass


class _Tools(object):
    def create_asset(self, name, folder, cls, factory):
        return Blueprint()


class AssetToolsHelpers(object):
    @staticmethod
    def get_asset_tools():
        return _Tools()


class EditorAssetLibrary(object):
    @staticmethod
    def save_loaded_asset(asset):
        return True

    @staticmethod
    def delete_loaded_asset(asset):
        return True

    @staticmethod
    def delete_asset(path):
        return True


class EdGraphPinType(object):
    def set_editor_property(self, name, value):
        # like the engine: FEdGraphPinType's fields are not editable from Python
        raise Exception("Property 'PinCategory' for attribute 'pin_category' on 'EdGraphPinType' is protected")


class BlueprintEditorLibrary(object):
    @staticmethod
    def add_member_variable(bp, name, pin):
        return isinstance(pin, EdGraphPinType)

    @staticmethod
    def get_basic_type_by_name(name):
        return EdGraphPinType()


class LevelEditorSubsystem(object):
    def is_in_play_in_editor(self):
        return _MODE == "pie"


def get_editor_subsystem(cls):
    return cls()
