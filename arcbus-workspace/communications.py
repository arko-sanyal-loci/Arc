"""Durable local team channels; display names are claims, not authenticated identities."""
from contextlib import closing
from pathlib import Path
import re
import sqlite3
import time
from core import Conflict, text


class Communications:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with closing(self.connect()) as db:
            db.executescript('''PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS channel_messages(
              seq INTEGER PRIMARY KEY, request_id TEXT UNIQUE NOT NULL,
              channel TEXT NOT NULL, sender TEXT NOT NULL, body TEXT NOT NULL,
              created_at REAL NOT NULL);
            CREATE INDEX IF NOT EXISTS channel_sequence ON channel_messages(channel,seq);
            ''')
        self.path.chmod(0o600)

    def connect(self):
        db=sqlite3.connect(self.path,timeout=15,isolation_level=None)
        db.row_factory=sqlite3.Row
        return db

    @staticmethod
    def channel(value):
        if not isinstance(value,str) or not re.fullmatch(r'[a-z0-9][a-z0-9_-]{0,39}',value):
            raise ValueError('Channel must be 1–40 lowercase letters, digits, underscores or hyphens')
        return value

    def send(self, channel, sender, body, request_id):
        channel=self.channel(channel)
        sender=text(sender,'sender',80); body=text(body,'message',12000)
        request_id=text(request_id,'request_id',100)
        with closing(self.connect()) as db:
            db.execute('BEGIN IMMEDIATE')
            try:
                row=db.execute('SELECT * FROM channel_messages WHERE request_id=?',(request_id,)).fetchone()
                if row:
                    if (row['channel'],row['sender'],row['body']) != (channel,sender,body):
                        raise Conflict('Request ID already used for different content')
                else:
                    db.execute('INSERT INTO channel_messages(request_id,channel,sender,body,created_at) VALUES(?,?,?,?,?)',
                               (request_id,channel,sender,body,time.time()))
                    row=db.execute('SELECT * FROM channel_messages WHERE request_id=?',(request_id,)).fetchone()
                db.commit()
                return dict(row)
            except Exception:
                db.rollback(); raise

    def read(self, channel='general', after=0):
        channel=self.channel(channel)
        if type(after) is not int or after<0: raise ValueError('Invalid cursor')
        with closing(self.connect()) as db:
            rows=[dict(r) for r in db.execute('SELECT * FROM channel_messages WHERE channel=? AND seq>? ORDER BY seq LIMIT 200',(channel,after))]
            channels=sorted({'general','engineering','operations'} | {r[0] for r in db.execute('SELECT DISTINCT channel FROM channel_messages')})
        return {'messages':rows,'cursor':rows[-1]['seq'] if rows else after,'channels':channels,
                'identity':'self-declared local display names'}
