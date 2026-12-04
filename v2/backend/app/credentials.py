"""Encrypted server credentials. Plaintext is never returned or exported as a profile."""
import os
import base64
import hashlib
from cryptography.fernet import Fernet, InvalidToken
from fastapi import HTTPException

def cipher():
    secret=os.getenv('MLP_SECRET_ENCRYPTION_KEY') or os.getenv('SUPABASE_SERVICE_ROLE_KEY')
    if not secret: raise HTTPException(503,'服务端尚未配置密钥加密，请配置 MLP_SECRET_ENCRYPTION_KEY 后重试')
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(('mlp-service-credentials-v1:'+secret).encode()).digest()))

def install(c):
    c.execute('CREATE TABLE IF NOT EXISTS service_credentials(name TEXT PRIMARY KEY,encrypted TEXT NOT NULL)')

def save(c,name,value):
    install(c)
    if not value:
        c.execute('DELETE FROM service_credentials WHERE name=?',(name,))
    else:
        encrypted=cipher().encrypt(value.encode()).decode()
        c.execute('INSERT INTO service_credentials VALUES(?,?) ON CONFLICT(name) DO UPDATE SET encrypted=excluded.encrypted',(name,encrypted))

def read(c,name):
    install(c)
    row=c.execute('SELECT encrypted FROM service_credentials WHERE name=?',(name,)).fetchone()
    if not row:return ''
    try:return cipher().decrypt(row[0].encode()).decode()
    except InvalidToken:raise HTTPException(503,'服务端加密配置发生变化，请重新保存接口密钥')
