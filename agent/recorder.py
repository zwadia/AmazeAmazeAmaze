"""Stream recorder: polls the free HTTP stream cursor and stores every packet.

The polling/backfill approach follows `ground.py` by Anudeep Gumpula (branch
`anudeep/recorder`). It uses only `GET /v1/company/stream`, which costs nothing.
"""
import threading
import time

WAKE_KINDS = ("action_receipt", "flight_playback")


class Recorder(threading.Thread):
    def __init__(self, api, store, cfg, log, stop_event, wake):
        super().__init__(name="recorder", daemon=True)
        self.api, self.store, self.cfg, self.log = api, store, cfg, log
        self.stop_event, self.wake = stop_event, wake
        self.first_poll_done = False

    def poll_once(self):
        """Fetch everything after our cursor. Returns the number of new packets."""
        epoch = self.store.get_kv("stream_epoch")
        after = self.store.last_seq(epoch) if epoch is not None else 0
        new_count = 0
        while True:
            page = self.api.get("/v1/company/stream", {"after_seq": after, "limit": 1000})
            page_epoch = self._epoch_of(page, after)
            if epoch is None or page_epoch != str(epoch):
                if epoch is not None:
                    self.log("stream_epoch_reset", old=epoch, new=page_epoch)
                epoch = page_epoch
                self.store.set_kv("stream_epoch", epoch)
                cursor = self.store.last_seq(epoch)
                if cursor != after:
                    after = cursor
                    continue  # refetch from this epoch's own cursor
            min_seq = page.get("min_available_seq") or 0
            if after and min_seq > after + 1:
                self.log("stream_gap", last_seq=after, min_available_seq=min_seq,
                         evicted_before_tick=page.get("buffer_evicted_before_tick"))
            self.store.set_kv("stream_cursor", {"epoch": epoch, "current_tick": page.get("current_tick"),
                                                "latest_seq": page.get("latest_seq")})
            packets = page.get("packets") or []
            for packet in packets:
                if self.store.save_packet(epoch, packet):
                    new_count += 1
                    self.handle(packet)
                after = max(after, packet["seq"])
            if not page.get("has_more") or not packets:
                break
        self.first_poll_done = True
        return new_count

    def _epoch_of(self, page, after):
        """The stream epoch for this page.

        The live HTTP cursor does not always include `stream_epoch`. When it is
        missing, a reset shows up as the server's newest sequence number being
        behind our cursor, and we count epochs locally.
        """
        if page.get("stream_epoch") is not None:
            return str(page["stream_epoch"])
        local = self.store.get_kv("local_epoch", 0)
        latest = page.get("latest_seq")
        if after and latest is not None and latest < after:
            local += 1
            self.store.set_kv("local_epoch", local)
        return f"local-{local}"

    def handle(self, packet):
        kind, data = packet.get("kind"), packet.get("data") or {}
        if kind == "telemetry_pulse":
            state = dict(data)
            state["tick"] = packet.get("tick", data.get("tick"))
            self.store.set_kv("company", state)
            return
        self.log("packet", kind=kind, tick=packet.get("tick"), seq=packet.get("seq"), data=data)
        # Packets replayed on the first poll are history, not news.
        if self.first_poll_done and kind in WAKE_KINDS:
            reason = kind
            if kind == "action_receipt" and data.get("ok") is False:
                reason = "action_failed"
            self.wake.trigger(reason)

    def run(self):
        delay = self.cfg["stream_poll_s"]
        while not self.stop_event.is_set():
            try:
                self.poll_once()
                delay = self.cfg["stream_poll_s"]
            except Exception as e:  # keep recording through transient failures
                self.log("recorder_error", error=repr(e)[:300])
                delay = min(delay * 2, 20)
            self.stop_event.wait(delay)


class Wake:
    """Lets any thread ask the strategist to run now, with a reason."""

    def __init__(self):
        self.event = threading.Event()
        self.lock = threading.Lock()
        self.reasons = []

    def trigger(self, reason):
        with self.lock:
            if reason not in self.reasons:
                self.reasons.append(reason)
        self.event.set()

    def wait(self, timeout):
        fired = self.event.wait(timeout)
        with self.lock:
            reasons, self.reasons = self.reasons, []
            self.event.clear()
        return reasons if fired else []
