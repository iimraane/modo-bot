import pytest
import sys
import os

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
from utils import context_manager
from core import config

class MockUser:
    def __init__(self, id, name, discriminator):
        self.id = id
        self.name = name
        self.discriminator = discriminator

class MockAttachment:
    def __init__(self, url, filename):
        self.url = url
        self.filename = filename

class MockMessage:
    def __init__(self, content, author, channel_id, attachments):
        self.content = content
        self.author = author
        self.channel = type('obj', (object,), {'id': channel_id})()
        self.attachments = attachments

@pytest.fixture(autouse=True)
def run_around_tests():
    # Setup
    context_manager.channel_context.clear()
    yield
    # Teardown
    context_manager.channel_context.clear()

def test_add_message_to_context():
    author = MockUser(id=1, name="TestUser", discriminator="1234")
    message = MockMessage(content="Hello world", author=author, channel_id=999, attachments=[])
    
    entry = context_manager.add_message_to_context(message)
    assert entry["text"] == "Hello world"
    assert entry["author"] == "TestUser#1234"
    assert len(context_manager.ctx_deque_for(999)) == 1

def test_prune_context(monkeypatch):
    import time
    
    # Mocktime to simulate time passing
    current_time = 1000.0
    monkeypatch.setattr(time, "time", lambda: current_time)
    
    author = MockUser(id=1, name="Old", discriminator="1")
    msg1 = MockMessage(content="Old Message directly", author=author, channel_id=999, attachments=[])
    
    context_manager.add_message_to_context(msg1)
    
    # Fast forward time beyond TTL
    current_time += config.CTX_TTL_SECONDS + 10
    
    # Add new message
    msg2 = MockMessage(content="New Message", author=author, channel_id=999, attachments=[])
    context_manager.add_message_to_context(msg2)
    
    # Prune should remove msg1 but keep msg2
    context_manager.prune_context(999)
    deque = context_manager.ctx_deque_for(999)
    assert len(deque) == 1
    assert deque[0]["text"] == "New Message"
