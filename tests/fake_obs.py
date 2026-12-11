"""A tiny obs-websocket 5 server for tests: Hello/Identify with optional
password, the read-only requests the Guide uses, and close code 4009 on a
wrong password (as OBS does). Records every request type it receives."""

from __future__ import annotations

import base64
import json
import threading

import numpy as np

from gamepilot.guide.obs import auth_string


def _jpeg(color):
    import cv2

    img = np.zeros((90, 160, 3), np.uint8)
    img[:] = color[::-1]
    ok, buf = cv2.imencode(".jpg", img)
    assert ok
    return "data:image/jpg;base64," + base64.b64encode(buf.tobytes()).decode()


class FakeObs:
    def __init__(self, password="", port=0):
        from websockets.sync.server import serve

        self.password = password
        self.requests = []
        self.scenes = {"Gameplay": (200, 40, 40), "BRB": (10, 10, 10)}
        self.program = "Gameplay"
        self.server = serve(self._handler, "127.0.0.1", port, subprotocols=["obswebsocket.json"])
        self.port = self.server.socket.getsockname()[1]
        self.url = f"ws://127.0.0.1:{self.port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def _handler(self, ws):
        hello = {"obsWebSocketVersion": "5.5.4", "rpcVersion": 1}
        salt, challenge = "c2FsdA==", "Y2hhbGxlbmdl"
        if self.password:
            hello["authentication"] = {"salt": salt, "challenge": challenge}
        ws.send(json.dumps({"op": 0, "d": hello}))
        ident = json.loads(ws.recv())
        if self.password and ident["d"].get("authentication") != auth_string(
            self.password, salt, challenge
        ):
            ws.close(4009, "Authentication failed.")
            return
        ws.send(json.dumps({"op": 2, "d": {"negotiatedRpcVersion": 1}}))
        for raw in ws:
            msg = json.loads(raw)
            d = msg["d"]
            rt = d["requestType"]
            self.requests.append(rt)
            ok, data = True, {}
            if rt == "GetCurrentProgramScene":
                data = {"currentProgramSceneName": self.program}
            elif rt == "GetSceneList":
                data = {
                    "currentProgramSceneName": self.program,
                    "scenes": [{"sceneName": n} for n in self.scenes],
                }
            elif rt == "GetInputList":
                data = {"inputs": [{"inputName": "Elgato 4K X", "inputKind": "dshow_input"}]}
            elif rt == "GetSourceScreenshot":
                name = d["requestData"]["sourceName"]
                if name in self.scenes:
                    data = {"imageData": _jpeg(self.scenes[name])}
                else:
                    ok = False
            status = {"result": ok, "code": 100 if ok else 600}
            if not ok:
                status["comment"] = "No source was found by the name of `x`."
            resp = {"requestType": rt, "requestId": d["requestId"], "requestStatus": status}
            if ok:
                resp["responseData"] = data
            ws.send(json.dumps({"op": 7, "d": resp}))

    def stop(self):
        self.server.shutdown()
