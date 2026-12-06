"""Loopback-only PQ peer transport with receiver challenges and pinned keys.

Each connection permits one challenge-bound request. KEM envelopes protect both
directions. This lab does not claim forward secrecy with long-lived KEM keys.
"""
import secrets
import socket
import struct
import threading
from socketserver import TCPServer, BaseRequestHandler

from .crypto import MAX_FRAME, canonical, parse, verify, seal, unseal, require

def read_frame(stream):
    def exact(length):
        result = bytearray()
        while len(result) < length:
            part = stream.recv(length-len(result))
            require(part, 'Truncated peer frame')
            result.extend(part)
        return bytes(result)
    size = struct.unpack('!I',exact(4))[0]
    require(0 < size <= MAX_FRAME, 'Peer frame size')
    return parse(exact(size))

def write_frame(stream, value):
    data = canonical(value)
    stream.sendall(struct.pack('!I',len(data))+data)

class PeerServer:
    def __init__(self, identity, network, trusted_contacts, factory):
        require(type(trusted_contacts) is list and trusted_contacts, 'Pinned peers required')
        contacts = {c['payload']['node']:c for c in trusted_contacts}
        require(len(contacts) == len(trusted_contacts), 'Duplicate pinned peer')
        for contact in contacts.values(): verify(contact,network,'contact')
        class Handler(BaseRequestHandler):
            def handle(handler):
                handler.request.settimeout(5)
                challenge = secrets.token_hex(32)
                write_frame(handler.request,identity.signed(network,'challenge',{'nonce':challenge}))
                try:
                    envelope = read_frame(handler.request)
                    sender = envelope['payload']['node']
                    require(sender in contacts, 'Untrusted peer')
                    request = unseal(identity,envelope,network,sender)
                    require(type(request) is dict and set(request) == {'challenge','request'} and request['challenge'] == challenge, 'Stale challenge')
                    result = self.worker(request['request'])
                    response = {'challenge':challenge,'ok':True,'result':result}
                except Exception as error:
                    # No secret values or incoming payloads in error responses.
                    if 'sender' not in locals() or sender not in contacts: return
                    response = {'challenge':challenge,'ok':False,'error':type(error).__name__}
                write_frame(handler.request,seal(identity,contacts[sender],network,response))
        self.server = TCPServer(('127.0.0.1',0),Handler)
        self.ready = threading.Event()
        self.worker = None
        self.start_error = None
        def run():
            try:
                with factory() as worker:
                    self.worker = worker
                    self.ready.set()
                    self.server.serve_forever(poll_interval=0.05)
            except BaseException as error:
                self.start_error = error
                self.ready.set()
        self.thread = threading.Thread(target=run,daemon=True)
        self.thread.start()
        require(self.ready.wait(10), 'Peer initialization timed out')
        if self.start_error:
            self.server.server_close()
            raise self.start_error

    @property
    def address(self): return self.server.server_address

    def close(self):
        if self.thread.is_alive(): self.server.shutdown()
        self.server.server_close()
        self.thread.join(10)
        require(not self.thread.is_alive(), 'Peer did not stop')

def request(identity, server_contact, network, address, command):
    require(address[0] == '127.0.0.1', 'Lab transport accepts loopback destinations only')
    server_id = server_contact['payload']['node']
    with socket.create_connection(address,timeout=5) as stream:
        challenge = verify(read_frame(stream),network,'challenge',server_id)
        require(type(challenge) is dict and set(challenge) == {'nonce'}, 'Challenge fields')
        write_frame(stream,seal(identity,server_contact,network,{'challenge':challenge['nonce'],'request':command}))
        response = unseal(identity,read_frame(stream),network,server_id)
        require(response['challenge'] == challenge['nonce'], 'Response challenge mismatch')
        require(response['ok'], 'Peer rejected request: '+response.get('error','unknown'))
        return response['result']
