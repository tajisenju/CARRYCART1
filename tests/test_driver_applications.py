"""Public driver applications must work signed out and require Owner review."""
import io
import json
import os
import tempfile
import unittest
from unittest.mock import patch

from app import CarryCartApp
from test_carrycart import Client


class DriverApplicationTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.environment=patch.dict(os.environ,{
            'CARRYCART_DATA_DIR':self.temp.name,'RPF_OWNER_LOGIN_CODE':'24681357',
        })
        self.environment.start()
        self.addCleanup(self.environment.stop)
        self.app=CarryCartApp(root=self.temp.name,demo_enabled=False,production=False)
        self.owner=Client(self.app)
        self.assertEqual(self.owner.post('/api/auth/owner-code',{'code':'24681357'})[0],200)
        self.person={'name':'Driver Applicant','email':'applicant@example.com','password':'applicant-pass-123'}

    def enable(self):
        status,payload=self.owner.patch('/api/owner/settings',{'public_driver_signup':True})
        self.assertEqual(status,200,payload)

    def test_disabled_applications_are_rejected_without_requiring_login(self):
        status,payload=Client(self.app).post('/api/driver/apply',self.person)
        self.assertEqual(status,403,payload)
        self.assertEqual(payload['error'],'Public driver applications are disabled.')

    def test_signed_out_person_applies_owner_approves_then_driver_can_sign_in(self):
        self.enable()
        candidate=Client(self.app)
        status,payload=candidate.post('/api/driver/apply',self.person)
        self.assertEqual(status,201,payload)
        self.assertEqual(candidate.get('/api/me')[1]['user'],None)
        self.assertEqual(candidate.post('/api/auth/login',{'role':'driver','email':self.person['email'],'password':self.person['password']})[0],401)
        status,payload=self.owner.get('/api/owner/applications')
        self.assertEqual(status,200)
        application=next(item for item in payload['applications'] if item['email']==self.person['email'])
        self.assertEqual(application['status'],'pending')
        self.assertEqual(self.owner.post('/api/owner/applications/'+str(application['id']),{'approved':True})[0],200)
        status,payload=candidate.post('/api/auth/login',{'role':'driver','email':self.person['email'],'password':self.person['password']})
        self.assertEqual(status,200,payload)
        self.assertEqual(payload['user']['role'],'driver')
        self.assertEqual(candidate.get('/api/owner/applications')[0],403)

    def test_signed_in_accounts_cannot_submit_public_application(self):
        self.enable()
        status,payload=self.owner.post('/api/driver/apply',self.person)
        self.assertEqual(status,400,payload)
        self.assertEqual(payload['error'],'Sign out before applying.')

    def test_public_application_keeps_same_origin_check(self):
        self.enable()
        body=json.dumps(self.person).encode()
        env={'REQUEST_METHOD':'POST','PATH_INFO':'/api/driver/apply','HTTP_HOST':'shop.example',
             'HTTP_ORIGIN':'https://evil.example','CONTENT_TYPE':'application/json',
             'CONTENT_LENGTH':str(len(body)),'wsgi.input':io.BytesIO(body)}
        recorded={}
        def start(status,headers):recorded.update(status=int(status.split()[0]))
        payload=json.loads(b''.join(self.app(env,start)))
        self.assertEqual(recorded['status'],403,payload)
        self.assertEqual(payload['error'],'Cross-site requests are not permitted.')
        self.assertEqual(self.owner.get('/api/owner/applications')[1]['applications'],[])


if __name__=='__main__':unittest.main()
