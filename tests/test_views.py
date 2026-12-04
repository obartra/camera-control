import pytest
from camera_control.auth import set_password
from camera_control.web import create_app
from test_web import web, call, login, ORIGIN

VIEW = dict(name='All cameras', ids=['e330','entry'], layout='focus', quality='economy')


def test_views_sync_between_sessions_and_remain_private(settings, web):
    client, store, _ = web
    assert call(client, '/api/views').status_code == 401
    login(client)
    assert call(client, '/api/views', 'PUT', json=VIEW).status_code == 403
    assert call(client, '/api/views', 'PUT', json=VIEW, headers={'Origin':ORIGIN}).json['views'] == [VIEW]
    second = create_app(settings, store).test_client()
    login(second)
    assert call(second, '/api/views').json['views'] == [VIEW]
    set_password(settings, 'other', 'another-secure-password')
    other = create_app(settings, store).test_client()
    call(other, '/api/auth/login', 'POST', json={'username':'other','password':'another-secure-password'}, headers={'Origin':ORIGIN})
    assert call(other, '/api/views').json['views'] == []
    call(other, '/api/views', 'DELETE', json={'name':VIEW['name']}, headers={'Origin':ORIGIN})
    assert call(client, '/api/views').json['views'] == [VIEW]
    call(second, '/api/views', 'DELETE', json={'name':VIEW['name']}, headers={'Origin':ORIGIN})
    assert call(client, '/api/views').json['views'] == []


@pytest.mark.parametrize('bad',[None, [], {}, VIEW|{'name':'x'*61}, VIEW|{'ids':['e330','e330']}, VIEW|{'ids':['unknown']}, VIEW|{'ids':[['e330']]}, VIEW|{'quality':'other'}, VIEW|{'layout':'other'}])
def test_view_validation(web, bad):
    client, _, _ = web
    login(client)
    assert call(client, '/api/views', 'PUT', json=bad, headers={'Origin':ORIGIN}).status_code == 400


def test_view_limit_allows_update_and_does_not_replace_other_names(web):
    client, _, _ = web
    login(client)
    for i in range(20):
        assert call(client, '/api/views', 'PUT', json=VIEW|{'name':str(i)}, headers={'Origin':ORIGIN}).status_code == 200
    assert call(client, '/api/views', 'PUT', json=VIEW, headers={'Origin':ORIGIN}).status_code == 400
    assert call(client, '/api/views', 'PUT', json=VIEW|{'name':'0','layout':'auto'}, headers={'Origin':ORIGIN}).status_code == 200
    assert len(call(client, '/api/views').json['views']) == 20
