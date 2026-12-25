"""What publication requires of the dispatch base and the pinned intake."""
from support.publishing import PublishingFixture


class CommitBaseTest(PublishingFixture):
    base_ref = 'HEAD'

    def test_a_dispatch_whose_base_names_no_branch_can_be_pushed_only(self):
        self.begin()
        self.publish('push', status=1, violation='permission_required')
        self.grant('push', 'pull-request', 'merge', tickets=[self.ticket])
        self.assertEqual(self.publish('push')['state'], 'pushed')
        self.assertEqual(self.remote('rev-parse', 'delivery'), self.reviews.head)
        for action in ('pull-request', 'merge'):
            self.publish(action, '--check', status=1, violation='publication_base')


class ReviewedIntakeTest(PublishingFixture):
    def test_the_final_review_binds_the_confirmed_text_the_ticket_is_pinned_to(self):
        self.begin()
        f, original = self.reviews, self.intake.read_text()
        f.retain_inputs()
        text = f.final[0]['requirements'].pop()
        self.assertIn('Local summary', (f.delivery / text['path']).read_text())
        f.review('final', mode='light', number=2, violation='intake_not_reviewed')
        f.final[0]['requirements'].append(f.retain('intake.md', original))
        f.review('final', mode='light', number=3, violation='intake_not_reviewed')
        f.final[0]['requirements'].append(text)
        self.assertTrue(f.review('final', mode='light', number=4))
