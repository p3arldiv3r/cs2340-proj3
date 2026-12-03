from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse
from .chat import answer_groups
from .models import InterestGroup, Membership


class GroupTests(TestCase):
    def setUp(self):
        self.owner = get_user_model().objects.create_user(username='owner', password='test-password')
        self.visitor = get_user_model().objects.create_user(username='visitor', password='test-password')
        self.group = InterestGroup.objects.create(name='Garden Friends', interest='Gardening', description='Share tips on growing flowers.', creator=self.owner)

    def test_create_requires_login(self):
        response = self.client.post(reverse('groups:create'), {'name': 'New'})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(InterestGroup.objects.count(), 1)

    def test_create_saves_creator_membership_and_rejects_duplicate(self):
        self.client.force_login(self.visitor)
        data = {'name': 'Book Friends', 'interest': 'Reading', 'description': 'Read together.'}
        self.assertEqual(self.client.post(reverse('groups:create'), data).status_code, 302)
        group = InterestGroup.objects.get(name='Book Friends')
        self.assertTrue(group.members.filter(pk=self.visitor.pk).exists())
        data['name'] = 'book friends'
        self.assertContains(self.client.post(reverse('groups:create'), data), 'already exists')
        self.assertEqual(InterestGroup.objects.count(), 2)

    def test_get_never_joins_and_post_is_idempotent(self):
        self.client.force_login(self.visitor)
        url = reverse('groups:detail', args=[self.group.pk])
        self.assertContains(self.client.get(url), 'Confirm and join')
        self.assertFalse(Membership.objects.exists())
        for _ in range(2):
            self.assertRedirects(self.client.post(url), url)
        self.assertEqual(Membership.objects.count(), 1)
        self.assertContains(self.client.get(url), 'You are a member')

    def test_join_requires_login_and_csrf(self):
        url = reverse('groups:detail', args=[self.group.pk])
        self.assertEqual(self.client.post(url).status_code, 302)
        secure = Client(enforce_csrf_checks=True)
        secure.force_login(self.visitor)
        self.assertEqual(secure.post(url).status_code, 403)
        self.assertFalse(Membership.objects.exists())

    def test_retrieval_is_grounded_and_current(self):
        answer = answer_groups('Find a gardening group')
        self.assertIn('Garden Friends', answer.text)
        self.assertIn('growing flowers', answer.sources[0].excerpt)
        self.group.description = 'Grow vegetables together.'
        self.group.save()
        self.assertIn('vegetables', answer_groups('Find a gardening group').text)
        self.assertFalse(answer_groups('Find an astronomy group').sources)
        self.group.delete()
        self.assertFalse(answer_groups('Find a gardening group').sources)

    def test_chat_creation_only_offers_review(self):
        self.client.force_login(self.visitor)
        response = self.client.post(reverse('assistant:ask'), {'question': 'Create a group called Book Friends'})
        self.assertEqual(response.status_code, 200)
        self.assertIn('name=Book+Friends', response.json()['group_actions'][0]['url'])
        self.assertEqual(InterestGroup.objects.count(), 1)

    def test_join_chat_returns_real_group_and_no_mutation(self):
        response = self.client.post(reverse('assistant:ask'), {'question': 'Join Garden Friends'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['sources'][0]['external_id'], f'group-{self.group.pk}')
        self.assertFalse(Membership.objects.exists())

    def test_server_rendered_chat_and_missing_group(self):
        response = self.client.post(reverse('assistant:chat'), {'question': 'Find a gardening group'})
        self.assertContains(response, 'Review and join: Garden Friends')
        self.assertContains(response, 'Saved community group record')
        self.assertEqual(self.client.get(reverse('groups:detail', args=[9999])).status_code, 404)

    def test_roster_only_visible_to_members(self):
        Membership.objects.create(group=self.group, user=self.owner)
        url = reverse('groups:detail', args=[self.group.pk])
        self.assertNotContains(self.client.get(url), '<li>owner</li>')
        self.client.force_login(self.owner)
        self.assertContains(self.client.get(url), '<li>owner</li>')

    def test_my_groups_only_lists_own_memberships(self):
        self.assertFalse(answer_groups('Show my groups').sources)
        self.assertFalse(answer_groups('Show my groups', self.visitor).sources)
        Membership.objects.create(group=self.group, user=self.visitor)
        self.assertEqual(len(answer_groups('Show my groups', self.visitor).sources), 1)
        self.assertFalse(answer_groups('Show my groups', self.owner).sources)

    def test_empty_form_does_not_create(self):
        self.client.force_login(self.visitor)
        self.assertContains(self.client.post(reverse('groups:create'), {}), 'This field is required')
        self.assertEqual(InterestGroup.objects.count(), 1)

    def test_program_list_route_still_wins(self):
        response = self.client.post(reverse('assistant:ask'), {'question': 'Show the groups you recommended'})
        self.assertEqual(response.json()['intent'], 'program_list')
