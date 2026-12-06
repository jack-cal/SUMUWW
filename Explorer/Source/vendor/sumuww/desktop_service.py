"""Keep the desktop event loop independent of node and cryptographic work.

The existing AppService owns all node, wallet and mining state in one child
process. Only its existing commands and public results cross a private pipe;
there is no socket, extra application, alternate data directory or new RPC API.
"""
from concurrent.futures import Future, InvalidStateError
import multiprocessing
from pathlib import Path
import queue
import threading

from .app_service import AppService
from .profiles import get_network


def _complete(future, success, value):
    try:
        if success:future.set_result(value)
        else:future.set_exception(RuntimeError(value))
    except InvalidStateError:
        pass  # A UI view may have cancelled an obsolete read request.


def _serve(connection, directory, options):
    replies = queue.Queue()
    def write():
        try:
            while True:
                reply = replies.get()
                if reply is None:
                    return
                connection.send(reply)
        except (EOFError, OSError):
            pass
    writer = threading.Thread(target=write, name='sumuww-desktop-replies', daemon=True)
    writer.start()
    service = None
    def finish(request, future):
        try:
            replies.put((request, True, future.result()))
        except Exception as error:
            replies.put((request, False, str(error)))
    try:
        while True:
            request, operation, arguments = connection.recv()
            try:
                if operation == 'start':
                    if service is None:
                        service = AppService(directory, **options)
                    future = service.start()
                elif operation == 'stop':
                    result = service.stop().result() if service is not None else {'stopped': True}
                    replies.put((request, True, result))
                    break
                elif service is None:
                    raise RuntimeError('Start the service before issuing commands')
                elif operation == 'cancel_mining':
                    future = service.cancel_mining()
                else:
                    future = service._submit(operation, *arguments)
                future.add_done_callback(lambda completed, request=request: finish(request, completed))
            except Exception as error:
                replies.put((request, False, str(error)))
                if operation == 'stop':
                    break
    except (EOFError, OSError):
        pass
    finally:
        try:
            if service is not None:
                service.stop().result()
        finally:
            replies.put(None)
            writer.join()
            connection.close()


class DesktopService(AppService):
    """Future-compatible facade; inherited public commands retain their API."""
    def __init__(self, directory, network='dora', **options):
        self.directory = Path(directory).expanduser().resolve()
        self.database = self.directory / 'node.sqlite'
        self.network = get_network(network)
        self._options = dict(options, network=network)
        self._control = threading.Lock()
        self._state = 'new'
        self._sequence = 0
        self._pending = {}
        self._outgoing = queue.Queue()
        self._process = None
        self._connection = None
        self._start_future = self._stop_future = None

    def _request(self, operation, arguments=()):
        self._sequence += 1
        future = Future()
        self._pending[self._sequence] = future
        self._outgoing.put((self._sequence, operation, arguments))
        return future

    def start(self):
        with self._control:
            if self._start_future is not None:
                return self._start_future
            if self._state != 'new':
                return self._failed('Service is closed; construct a new service to restart')
            context = multiprocessing.get_context('spawn')
            self._connection, child = context.Pipe()
            self._process = context.Process(target=_serve,
                args=(child, self.directory, self._options), name='SUMUWW node')
            try:
                self._process.start()
            except Exception as error:
                child.close()
                self._connection.close()
                self._state = 'stopped'
                self._start_future = self._failed(str(error))
                return self._start_future
            child.close()
            self._state = 'running'
            self._start_future = self._request('start')
            threading.Thread(target=self._write, name='sumuww-desktop-send', daemon=True).start()
            threading.Thread(target=self._read, name='sumuww-desktop-receive', daemon=True).start()
            return self._start_future

    @staticmethod
    def _failed(message):
        future = Future()
        future.set_exception(RuntimeError(message))
        return future

    def _submit(self, operation, *arguments):
        with self._control:
            if self._state != 'running':
                return self._failed('Start the service before issuing commands, or wait for shutdown')
            return self._request(operation, arguments)

    def cancel_mining(self):
        with self._control:
            if self._state != 'running':
                future = Future()
                future.set_result({})
                return future
            return self._request('cancel_mining')

    def stop(self):
        with self._control:
            if self._stop_future is not None:
                return self._stop_future
            if self._state in ('new', 'stopped'):
                self._state = 'stopped'
                self._stop_future = Future()
                self._stop_future.set_result({'stopped': True})
            else:
                self._state = 'stopping'
                self._stop_future = self._request('stop')
            return self._stop_future

    def _write(self):
        try:
            while True:
                request = self._outgoing.get()
                if request is None:
                    return
                self._connection.send(request)
        except (EOFError, OSError, ValueError):
            self._disconnect()

    def _read(self):
        try:
            while True:
                request, success, value = self._connection.recv()
                with self._control:
                    future = self._pending.pop(request, None)
                if future is self._stop_future:
                    self._process.join()
                if future is not None:
                    _complete(future, success, value)
        except (EOFError, OSError, ValueError):
            pass
        finally:
            self._disconnect()

    def _disconnect(self):
        with self._control:
            self._state = 'stopped'
            pending, self._pending = self._pending, {}
        self._outgoing.put(None)
        for future in pending.values():
            _complete(future, False, 'The node process closed before completing the request')
        if self._connection is not None:
            self._connection.close()
