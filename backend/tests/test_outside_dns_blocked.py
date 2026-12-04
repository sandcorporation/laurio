import socket

import pytest


def test_outside_names_do_not_resolve():
    with pytest.raises(socket.gaierror, match="바깥 주소"):
        socket.getaddrinfo("api.openai.com", 443)


def test_inside_names_and_addresses_resolve():
    assert socket.getaddrinfo("localhost", 80)
    assert socket.getaddrinfo("192.0.2.1", 80)
