"""Tor SOCKS5 transport with no direct fallback."""
import asyncio
import ipaddress
import json
import re
from pathlib import Path

SETTINGS_NAME = 'privacy-settings.json'

# Shared with the PC dialog and native Android confirmation. Choosing Cancel
# never invokes configure_privacy; these notices do not themselves start a router.
NOTICE_DIRECT = 'Direct connections usually connect faster and use fewer resources. Other peers can see your connection IP.'
NOTICE_TOR = 'Benefit: Tor helps hide your real IP from other peers.\n\nTrade-offs: Connecting and syncing may be slower, and battery and data use may increase. Transaction records remain public. If Tor fails, direct connections stay disabled.'


def settings(mode='direct', port=None):
    if mode not in ('direct', 'tor'):
        raise ValueError('Privacy mode must be direct or tor')
    port = 9050 if port is None else port
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError('Local privacy router port must be 1..65535')
    return {'mode': mode, 'port': port}


def load(directory):
    path = Path(directory)/SETTINGS_NAME
    if path.is_symlink():
        raise ValueError('Invalid privacy settings file')
    if not path.exists():
        return settings()
    # A damaged private-mode preference must not silently enable direct mode.
    if path.is_symlink() or path.stat().st_size > 1024:
        raise ValueError('Invalid privacy settings file')
    def unique(pairs):
        result = {}
        for key, item in pairs:
            if key in result:
                raise ValueError('Duplicate privacy settings field')
            result[key] = item
        return result
    value = json.loads(path.read_text(encoding='utf-8'), object_pairs_hook=unique)
    if type(value) is not dict or set(value) != {'mode', 'port'}:
        raise ValueError('Invalid privacy settings')
    if value['mode'] == 'i2p':
        # Old private sessions must never reconnect over direct TCP.
        settings('tor', value['port'])
        return settings('tor')
    return settings(**value)


def overlay_host(host):
    return host.endswith(('.onion', '.i2p'))


async def close(writer):
    if writer is None:
        return
    writer.close()
    try:
        await asyncio.wait_for(writer.wait_closed(), 1)
    except (OSError, TimeoutError):
        writer.transport.abort()


class Transport:
    def __init__(self, options):
        self.options = settings(**options)
        self.mode = self.options['mode']

    async def _socket(self):
        return await asyncio.open_connection('127.0.0.1', self.options['port'], limit=64*1024)

    async def open(self, target):
        if self.mode == 'tor':
            return await self._tor(target)
        raise ValueError('Direct TCP is managed by the checked peer resolver')

    async def _tor(self, target):
        host, port = target
        try:
            address = ipaddress.ip_address(host)
        except ValueError:
            encoded = host.encode('ascii')
            if (not 1 <= len(encoded) <= 253 or host.endswith('.i2p')
                    or not re.fullmatch(r'[a-zA-Z0-9.-]+', host)):
                raise ValueError('Invalid Tor destination')
            if host.endswith('.onion') and not re.fullmatch(r'[a-z2-7]{56}\.onion', host):
                raise ValueError('Tor requires a v3 onion address')
            destination = b'\x03' + bytes([len(encoded)]) + encoded
        else:
            if not address.is_global:
                raise ValueError('Tor does not dial private or local IP destinations')
            destination = bytes([1 if address.version == 4 else 4]) + address.packed
        reader, writer = await self._socket()
        try:
            writer.write(b'\x05\x01\x00'); await writer.drain()
            if await reader.readexactly(2) != b'\x05\x00':
                raise OSError('Tor SOCKS5 negotiation failed')
            writer.write(b'\x05\x01\x00' + destination + port.to_bytes(2, 'big'))
            await writer.drain()
            version, status, reserved, kind = await reader.readexactly(4)
            if version != 5 or status != 0 or reserved != 0:
                raise OSError('Tor SOCKS5 connection failed')
            if kind == 1:
                size = 4
            elif kind == 4:
                size = 16
            elif kind == 3:
                size = (await reader.readexactly(1))[0]
            else:
                raise OSError('Invalid Tor SOCKS5 response')
            await reader.readexactly(size+2)
            writer._sumuww_peer_identity = host
            return reader, writer
        except BaseException:
            await close(writer)
            raise
