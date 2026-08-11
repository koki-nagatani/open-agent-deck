from dataclasses import dataclass

from agent_console.application.event_router import EventRouter
from agent_console.application.ports.bridge_reporter import BridgeReporter
from agent_console.application.ports.console_input import ConsoleInput
from agent_console.application.ports.event_decoder import EventDecoder


@dataclass(slots=True)
class Bridge:
    input_source: ConsoleInput
    decoder: EventDecoder
    router: EventRouter
    reporter: BridgeReporter

    def run(self) -> None:
        keys = self.input_source.read_keys()
        started = False
        try:
            self.reporter.started()
            started = True
            for key in keys:
                try:
                    self.router.route(self.decoder.event_for_key(key))
                except ValueError as error:
                    self.reporter.rejected(key, error)
        finally:
            close = getattr(keys, "close", None)
            if close is not None:
                close()
            if started:
                self.reporter.stopped()
