import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import logging
import os
from secrets import compare_digest
from urllib.parse import urlsplit

from .desk import principal
from .domain import ROUTE
from .primitives import Problem, decode, record, stable


LIMIT = 512 * 1024
LOG = logging.getLogger(__name__)


def authorized(header, *, write=False):
    if not header:
        if write:
            raise Problem('OPERATOR_TOKEN_REQUIRED', status=401)
        return principal('reader','anonymous')
    kind, _, value = header.partition(' ')
    if kind == 'Bearer' and value.isascii():
        for role in ('operator','reviewer','reader'):
            token = os.environ.get(f'SERVICE_{role.upper()}_TOKEN')
            if token and token.isascii() and compare_digest(value,token):
                if write and role != 'operator':
                    raise Problem('OPERATOR_ROLE_REQUIRED', status=403)
                return principal(role,'http-'+role)
    raise Problem('INVALID_BEARER_TOKEN', status=401)


from dataclasses import dataclass


@dataclass(frozen=True)
class Endpoint:
    action: object
    subject: str

    def __call__(self, body, auth):
        if self.subject == 'public':
            return self.action()
        if self.subject == 'status':
            authorized(auth,write=True)
            return self.action()
        who = authorized(auth,write=self.subject=='operator')
        payload = record(body,'body')
        return self.action(payload,who) if self.subject=='reader' else self.action(payload)


def endpoints(desk):
    protected = (('/api/import',desk.stage),('/api/publish',desk.release),('/api/rollback',desk.restore),('/api/signals',desk.update))
    getters = (('/healthz',desk.health,'public'),('/api/state',desk.inspect,'status'))
    readers = ((ROUTE,desk.lookup),(ROUTE+'/batch',desk.lookup_many))
    ordered = {('GET',uri):Endpoint(call,level) for uri,call,level in getters}
    ordered.update({('POST',uri):Endpoint(call,'operator') for uri,call in protected})
    ordered.update({('POST',uri):Endpoint(call,'reader') for uri,call in readers})
    info = {'reads':['GET /routes',*[' '.join(pair) for pair,rule in ordered.items() if rule.subject!='operator']],
            'operator':[f'POST {uri}' for uri,_ in protected]}
    ordered['GET','/routes'] = Endpoint(lambda:info,'public')
    return ordered


def dispatch(desk, method, path, data=None, authorization=None):
    directory = endpoints(desk)
    try:
        target = directory[method,path]
    except KeyError:
        if path in {route for _,route in directory}:
            raise Problem('METHOD_NOT_ALLOWED',status=405) from None
        raise Problem('ROUTE_NOT_FOUND',status=404) from None
    return 200,target(data,authorization)


def request_handler(desk):
    class Gateway(BaseHTTPRequestHandler):
        timeout = 8

        def incoming(self):
            if self.headers.get_content_type() != 'application/json' or self.headers.get('Transfer-Encoding'):
                raise Problem('APPLICATION_JSON_REQUIRED',status=415)
            headers = self.headers.get_all('Content-Length',())
            count = len(headers)
            if count != 1 or re.fullmatch('[0-9]{1,8}',headers[0]) is None:
                raise Problem('VALID_CONTENT_LENGTH_REQUIRED',status=411)
            body_size = int(headers[0])
            if not 0 < body_size <= LIMIT:
                raise Problem('PAYLOAD_TOO_LARGE_OR_EMPTY',status=413)
            payload = self.rfile.read(body_size)
            if len(payload)!=body_size:
                raise Problem('INCOMPLETE_REQUEST')
            return decode(payload)

        def run_request(self):
            try:
                location = urlsplit(self.path)
                body = self.incoming() if self.command=='POST' else None
                code,document = dispatch(desk,self.command,location.path,body,self.headers.get('Authorization'))
            except Problem as declined:
                code,document = declined.status,declined.response()
            except TimeoutError:
                code,document = 408,{'error':'REQUEST_TIMED_OUT'}
            except Exception:
                LOG.exception('HTTP processing failed')
                code,document = 500,{'error':'INTERNAL_ERROR'}
            rendered = stable(document).encode()
            self.send_response(code)
            for header,value in {'Cache-Control':'no-store','Content-Type':'application/json; charset=utf-8',
                                 'Content-Length':str(len(rendered))}.items():
                self.send_header(header,value)
            self.end_headers()
            self.wfile.write(rendered)

        do_GET = run_request
        do_POST = run_request
    return Gateway


def server(desk,host,port):
    with ThreadingHTTPServer((host,port),request_handler(desk)) as http:
        print(stable({'listening':str(host),'port':http.server_port,'healthz':'/healthz'}),flush=True)
        http.serve_forever()
