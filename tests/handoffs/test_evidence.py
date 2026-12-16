"""evidence verify accepts only the retained original."""
import hashlib

from support.inspection import InspectionFixture


class EvidenceVerificationTest(InspectionFixture):
    def test_verify_retained_original(self):
        run = self.root / 'run'
        run.mkdir()
        path = run / 'result.bin'
        content = b'original\x00\xff'
        digest = hashlib.sha256(content).hexdigest()
        args = ('evidence', 'verify', run, path, digest)
        self.inspect(*args, status=1)
        path.write_bytes(content)
        data = self.inspect(*args)['data']
        self.assertEqual(data['path'], str(path))
        self.assertEqual(data['sha256'], digest)
        path.write_bytes(b'tampered')
        self.inspect(*args, status=1)
        path.unlink()
        other = run / 'copy.bin'
        other.write_bytes(content)
        path.symlink_to(other)
        self.inspect(*args, status=1)
        outside = self.root / 'outside.bin'
        outside.write_bytes(content)
        self.inspect('evidence', 'verify', run, outside, digest, status=1)
