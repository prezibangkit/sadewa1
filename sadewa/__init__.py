import socket
import sys
import pymysql

# Pastikan versi MySQLdb yang dilaporkan PyMySQL memenuhi syarat minimum Django 4.2 & 5.2
if getattr(pymysql, 'version_info', (0, 0, 0)) < (2, 2, 1):
    pymysql.version_info = (2, 2, 1, 'final', 0)

pymysql.install_as_MySQLdb()


def _enable_dual_stack_runserver():
    """
    Mengaktifkan dual-stack IPv4 + IPv6 pada Django development server (runserver)
    ketika di-bind ke 0.0.0.0 agar akses melalui http://localhost:8000/ (::1),
    http://127.0.0.1:8000/, maupun IP LAN IPv4 merespons instan tanpa jeda
    fallback IPv6 2 detik pada Windows.
    """
    if not getattr(socket, 'has_ipv6', False) or not hasattr(socket, 'IPV6_V6ONLY'):
        return
    try:
        from django.core.servers.basehttp import WSGIServer, WSGIRequestHandler

        if getattr(WSGIServer, '_dual_stack_patched', False):
            return

        _orig_init = WSGIServer.__init__
        _orig_server_bind = WSGIServer.server_bind

        def _dual_stack_init(self, server_address, RequestHandlerClass=None, bind_and_activate=True, *args, **kwargs):
            self._use_dual_stack = False
            if isinstance(server_address, tuple) and len(server_address) >= 2 and server_address[0] == '0.0.0.0':
                self.address_family = socket.AF_INET6
                self._use_dual_stack = True
                server_address = ('::', server_address[1])
            try:
                _orig_init(self, server_address, RequestHandlerClass, bind_and_activate=bind_and_activate, *args, **kwargs)
            except Exception:
                if getattr(self, '_use_dual_stack', False):
                    self._use_dual_stack = False
                    self.address_family = socket.AF_INET
                    orig_addr = ('0.0.0.0', server_address[1])
                    _orig_init(self, orig_addr, RequestHandlerClass, bind_and_activate=bind_and_activate, *args, **kwargs)
                else:
                    raise

        def _dual_stack_server_bind(self):
            if getattr(self, '_use_dual_stack', False):
                try:
                    self.socket.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
                except Exception:
                    pass
            return _orig_server_bind(self)

        _orig_get_environ = WSGIRequestHandler.get_environ

        def _normalized_get_environ(self):
            env = _orig_get_environ(self)
            remote = env.get('REMOTE_ADDR', '')
            if remote.startswith('::ffff:'):
                env['REMOTE_ADDR'] = remote[7:]
            elif remote == '::1':
                env['REMOTE_ADDR'] = '127.0.0.1'
            return env

        WSGIServer.__init__ = _dual_stack_init
        WSGIServer.server_bind = _dual_stack_server_bind
        WSGIRequestHandler.get_environ = _normalized_get_environ
        WSGIServer._dual_stack_patched = True
    except Exception:
        pass


if any('runserver' in str(arg) for arg in sys.argv):
    _enable_dual_stack_runserver()
