"""Small OBS Studio obs-websocket 5 adapter. No credentials are logged or stored."""

from __future__ import annotations

import base64
import hashlib
import json
from pathlib import Path
import uuid

import websocket


class ObsError(RuntimeError):
    pass


class ObsClient:
    def __init__(self, host: str = "127.0.0.1", port: int = 4455, password: str = "", timeout: float = 5.0, event_subscriptions: int = 0):
        self.host = host
        self.port = port
        self.password = password
        self.timeout = timeout
        self.event_subscriptions = event_subscriptions
        self._socket = None

    def __enter__(self) -> "ObsClient":
        self.connect()
        return self

    def __exit__(self, *_args) -> None:
        self.close()

    def connect(self) -> None:
        if self._socket is not None:
            return
        if self.host not in {"127.0.0.1", "localhost", "::1"}:
            raise ObsError("เพื่อความปลอดภัย รุ่นนี้เชื่อม OBS บนเครื่องเดียวกันเท่านั้น")
        socket = websocket.create_connection(f"ws://{self.host}:{self.port}", timeout=self.timeout)
        try:
            hello = json.loads(socket.recv())
            if hello.get("op") != 0:
                raise ObsError("OBS ไม่ส่งข้อความเริ่มต้นของ obs-websocket")
            identify = {"rpcVersion": 1, "eventSubscriptions": self.event_subscriptions}
            authentication = hello.get("d", {}).get("authentication")
            if authentication:
                secret = base64.b64encode(hashlib.sha256((self.password + authentication["salt"]).encode()).digest()).decode()
                identify["authentication"] = base64.b64encode(hashlib.sha256((secret + authentication["challenge"]).encode()).digest()).decode()
            socket.send(json.dumps({"op": 1, "d": identify}))
            reply = json.loads(socket.recv())
            if reply.get("op") != 2:
                raise ObsError("OBS ปฏิเสธการเชื่อมต่อ: ตรวจรหัสผ่านและการเปิด WebSocket")
            self._socket = socket
        except Exception:
            socket.close()
            raise

    def close(self) -> None:
        if self._socket is not None:
            self._socket.close()
            self._socket = None

    def request(self, kind: str, data: dict | None = None) -> dict:
        if self._socket is None:
            self.connect()
        request_id = uuid.uuid4().hex
        payload = {"requestType": kind, "requestId": request_id}
        if data is not None:
            payload["requestData"] = data
        self._socket.send(json.dumps({"op": 6, "d": payload}))
        while True:
            message = json.loads(self._socket.recv())
            if message.get("op") != 7 or message.get("d", {}).get("requestId") != request_id:
                continue
            reply = message["d"]
            status = reply["requestStatus"]
            if not status.get("result"):
                raise ObsError(f"OBS {kind}: {status.get('comment') or status.get('code')}")
            return reply.get("responseData", {})

    def recv_event(self) -> tuple[str, dict]:
        if self._socket is None:
            self.connect()
        while True:
            message = json.loads(self._socket.recv())
            if message.get("op") == 5:
                data = message["d"]
                return data["eventType"], data.get("eventData", {})

    def health(self) -> dict:
        version = self.request("GetVersion")
        stats = self.request("GetStats")
        recording = self.request("GetRecordStatus")
        return {
            "obs_version": version["obsVersion"],
            "websocket_version": version["obsWebSocketVersion"],
            "fps": stats["activeFps"],
            "cpu_percent": stats["cpuUsage"],
            "recording": recording["outputActive"],
        }

    def ensure_scene(self, name: str) -> None:
        scenes = self.request("GetSceneList")["scenes"]
        if not any(scene["sceneName"] == name for scene in scenes):
            self.request("CreateScene", {"sceneName": name})

    def ensure_image_input(self, scene_name: str, input_name: str, path: Path) -> None:
        self.ensure_scene(scene_name)
        inputs = self.request("GetInputList")["inputs"]
        settings = {"file": str(path.resolve()), "unload": False}
        if any(item["inputName"] == input_name for item in inputs):
            self.request("SetInputSettings", {"inputName": input_name, "inputSettings": settings, "overlay": True})
        else:
            self.request("CreateInput", {"sceneName": scene_name, "inputName": input_name, "inputKind": "image_source", "inputSettings": settings, "sceneItemEnabled": True})
        self.request("SetCurrentProgramScene", {"sceneName": scene_name})

    def screenshot(self, source_name: str, width: int = 512, height: int = 512) -> bytes:
        result = self.request("GetSourceScreenshot", {"sourceName": source_name, "imageFormat": "png", "imageWidth": width, "imageHeight": height})
        encoded = result["imageData"].split(",", 1)[1]
        return base64.b64decode(encoded)

    def set_mic_sync(self, input_name: str, milliseconds: int) -> int:
        self.request("SetInputAudioSyncOffset", {"inputName": input_name, "inputAudioSyncOffset": int(milliseconds)})
        value = self.request("GetInputAudioSyncOffset", {"inputName": input_name})["inputAudioSyncOffset"]
        return round(value)

    def microphone_inputs(self) -> list[dict]:
        return [item for item in self.request("GetInputList")["inputs"] if item["inputKind"] == "wasapi_input_capture"]

    def microphone_devices(self, input_name: str = "Mic/Aux") -> list[dict]:
        return self.request("GetInputPropertiesListPropertyItems", {"inputName": input_name, "propertyName": "device_id"})["propertyItems"]

    def select_microphone(self, input_name: str, device_id: str) -> None:
        devices = self.microphone_devices(input_name)
        if not any(item["itemValue"] == device_id and item["itemEnabled"] for item in devices):
            raise ObsError("ไม่พบไมค์ที่เลือกใน OBS")
        self.request("SetInputSettings", {"inputName": input_name, "inputSettings": {"device_id": device_id}, "overlay": True})

    def mic_path_health(self, input_name: str) -> dict:
        inputs = self.request("GetInputList")["inputs"]
        captures = [item for item in inputs if item["inputKind"] == "wasapi_input_capture"]
        selected = next((item for item in captures if item["inputName"] == input_name), None)
        if selected is None:
            raise ObsError("ไม่พบแหล่งไมค์ใน OBS")
        unmuted = []
        for item in captures:
            status = self.request("GetInputMute", {"inputName": item["inputName"]})
            if not status["inputMuted"]:
                unmuted.append(item["inputName"])
        desktop = []
        for item in inputs:
            if item["inputKind"] == "wasapi_output_capture" and not self.request("GetInputMute", {"inputName": item["inputName"]})["inputMuted"]:
                desktop.append(item["inputName"])
        monitor = self.request("GetInputAudioMonitorType", {"inputName": input_name})["monitorType"]
        return {"selected": input_name, "unmuted_capture_inputs": unmuted, "desktop_capture_inputs": desktop, "monitor_type": monitor, "single_path": unmuted == [input_name] and monitor == "OBS_MONITORING_TYPE_NONE"}

    def record_seconds(self, seconds: float, folder: Path) -> Path:
        import time
        from .media import verify_video
        folder.mkdir(parents=True, exist_ok=True)
        self.request("SetRecordDirectory", {"recordDirectory": str(folder.resolve())})
        self.request("StartRecord")
        try:
            time.sleep(seconds)
        finally:
            result = self.request("StopRecord")
        path = Path(result["outputPath"])
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            if path.is_file() and path.stat().st_size > 1024 and verify_video(path):
                return path
            time.sleep(0.25)
        raise ObsError("OBS ไม่สร้างไฟล์บันทึกที่เปิดตรวจได้")
