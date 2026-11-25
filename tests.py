import os
os.environ['DATABASE_URL'] = 'sqlite://'

from datetime import datetime, timezone, timedelta
import unittest
from app import app, db
from app.models import User, Post, Comment


class UserModelCase(unittest.TestCase):
    def setUp(self):
        self.app_context = app.app_context()
        self.app_context.push()
        db.create_all()

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        self.app_context.pop()

    def test_password_hashing(self):
        u = User(username='susan', email='susan@example.com')
        u.set_password('cat')
        self.assertFalse(u.check_password('dog'))
        self.assertTrue(u.check_password('cat'))

    def test_avatar(self):
        u = User(username='john', email='john@example.com')
        self.assertEqual(u.avatar(128), ('https://www.gravatar.com/avatar/'
                                         'd4c74594d841139328695756648b6bd6'
                                         '?d=identicon&s=128'))

    def test_follow(self):
        u1 = User(username='john', email='john@example.com')
        u2 = User(username='susan', email='susan@example.com')
        db.session.add(u1)
        db.session.add(u2)
        db.session.commit()
        following = db.session.scalars(u1.following.select()).all()
        followers = db.session.scalars(u2.followers.select()).all()
        self.assertEqual(following, [])
        self.assertEqual(followers, [])

        u1.follow(u2)
        db.session.commit()
        self.assertTrue(u1.is_following(u2))
        self.assertEqual(u1.following_count(), 1)
        self.assertEqual(u2.followers_count(), 1)
        u1_following = db.session.scalars(u1.following.select()).all()
        u2_followers = db.session.scalars(u2.followers.select()).all()
        self.assertEqual(u1_following[0].username, 'susan')
        self.assertEqual(u2_followers[0].username, 'john')

        u1.unfollow(u2)
        db.session.commit()
        self.assertFalse(u1.is_following(u2))
        self.assertEqual(u1.following_count(), 0)
        self.assertEqual(u2.followers_count(), 0)

    def test_follow_posts(self):
        # create four users
        u1 = User(username='john', email='john@example.com')
        u2 = User(username='susan', email='susan@example.com')
        u3 = User(username='mary', email='mary@example.com')
        u4 = User(username='david', email='david@example.com')
        db.session.add_all([u1, u2, u3, u4])

        # create four posts (in the past, future posts count as scheduled)
        now = datetime.now(timezone.utc) - timedelta(minutes=1)
        p1 = Post(body="post from john", author=u1,
                  timestamp=now + timedelta(seconds=1))
        p2 = Post(body="post from susan", author=u2,
                  timestamp=now + timedelta(seconds=4))
        p3 = Post(body="post from mary", author=u3,
                  timestamp=now + timedelta(seconds=3))
        p4 = Post(body="post from david", author=u4,
                  timestamp=now + timedelta(seconds=2))
        db.session.add_all([p1, p2, p3, p4])
        db.session.commit()

        # setup the followers
        u1.follow(u2)  # john follows susan
        u1.follow(u4)  # john follows david
        u2.follow(u3)  # susan follows mary
        u3.follow(u4)  # mary follows david
        db.session.commit()

        # check the following posts of each user
        f1 = db.session.scalars(u1.following_posts()).all()
        f2 = db.session.scalars(u2.following_posts()).all()
        f3 = db.session.scalars(u3.following_posts()).all()
        f4 = db.session.scalars(u4.following_posts()).all()
        self.assertEqual(f1, [p2, p4, p1])
        self.assertEqual(f2, [p2, p3])
        self.assertEqual(f3, [p3, p4])
        self.assertEqual(f4, [p4])

    def test_like(self):
        u1 = User(username='john', email='john@example.com')
        u2 = User(username='susan', email='susan@example.com')
        p = Post(body="post from susan", author=u2)
        db.session.add_all([u1, u2, p])
        db.session.commit()
        self.assertFalse(u1.has_liked(p))
        self.assertEqual(p.likes_count(), 0)

        u1.like(p)
        u2.like(p)
        u1.like(p)  # liking twice must not count twice
        db.session.commit()
        self.assertTrue(u1.has_liked(p))
        self.assertEqual(p.likes_count(), 2)

        u1.unlike(p)
        db.session.commit()
        self.assertFalse(u1.has_liked(p))
        self.assertEqual(p.likes_count(), 1)

    def test_saved_posts(self):
        u1 = User(username='john', email='john@example.com')
        u2 = User(username='susan', email='susan@example.com')
        p1 = Post(body="first", author=u2)
        p2 = Post(body="second", author=u2)
        db.session.add_all([u1, u2, p1, p2])
        db.session.commit()

        u1.save_post(p2)
        db.session.commit()
        u1.save_post(p1)
        db.session.commit()
        self.assertTrue(u1.has_saved(p1))
        self.assertFalse(u2.has_saved(p1))
        # most recently saved first
        saved = db.session.scalars(u1.saved_posts_query()).all()
        self.assertEqual(saved, [p1, p2])
        self.assertEqual(db.session.scalars(u2.saved_posts_query()).all(), [])

        u1.unsave_post(p1)
        db.session.commit()
        saved = db.session.scalars(u1.saved_posts_query()).all()
        self.assertEqual(saved, [p2])

    def test_block(self):
        u1 = User(username='john', email='john@example.com')
        u2 = User(username='susan', email='susan@example.com')
        p = Post(body="post from susan", author=u2)
        db.session.add_all([u1, u2, p])
        db.session.commit()
        u1.follow(u2)
        u2.follow(u1)
        u1.save_post(p)
        db.session.commit()

        u1.block(u2)
        db.session.commit()
        self.assertTrue(u1.is_blocking(u2))
        self.assertFalse(u2.is_blocking(u1))
        # blocking removes the follow relationship both ways
        self.assertFalse(u1.is_following(u2))
        self.assertFalse(u2.is_following(u1))
        # posts of the blocked user are hidden from feeds and saved list
        self.assertEqual(db.session.scalars(u1.following_posts()).all(), [])
        self.assertEqual(db.session.scalars(u1.saved_posts_query()).all(), [])
        hidden = db.session.scalars(u2.hidden_user_ids()).all()
        self.assertEqual(hidden, [u1.id])

        u1.unblock(u2)
        db.session.commit()
        self.assertFalse(u1.is_blocking(u2))
        self.assertEqual(db.session.scalars(u1.saved_posts_query()).all(), [p])

    def test_drafts_and_scheduled(self):
        u1 = User(username='john', email='john@example.com')
        u2 = User(username='susan', email='susan@example.com')
        now = datetime.now(timezone.utc)
        live = Post(body="live", author=u2, timestamp=now - timedelta(minutes=1))
        draft = Post(body="draft", author=u2, is_draft=True)
        scheduled = Post(body="scheduled", author=u2,
                         timestamp=now + timedelta(hours=1))
        db.session.add_all([u1, u2, live, draft, scheduled])
        db.session.commit()
        u1.follow(u2)
        db.session.commit()

        self.assertTrue(live.is_published())
        self.assertFalse(draft.is_published())
        self.assertFalse(scheduled.is_published())
        # only published posts appear in the followers' feed
        self.assertEqual(db.session.scalars(u1.following_posts()).all(),
                         [live])

        # once the scheduled time has passed the post shows up on its own
        scheduled.timestamp = now - timedelta(seconds=30)
        db.session.commit()
        self.assertTrue(scheduled.is_published())
        self.assertEqual(db.session.scalars(u1.following_posts()).all(),
                         [scheduled, live])


    def test_comments(self):
        u1 = User(username='john', email='john@example.com')
        u2 = User(username='susan', email='susan@example.com')
        u3 = User(username='mary', email='mary@example.com')
        p = Post(body="post from john", author=u1)
        db.session.add_all([u1, u2, u3, p])
        db.session.commit()
        self.assertEqual(p.comments_count(), 0)

        now = datetime.now(timezone.utc)
        c1 = Comment(body="first", author=u2, post=p,
                     timestamp=now - timedelta(seconds=2))
        c2 = Comment(body="second", author=u3, post=p,
                     timestamp=now - timedelta(seconds=1))
        db.session.add_all([c1, c2])
        db.session.commit()
        self.assertEqual(p.comments_count(), 2)
        # comments are shown oldest first
        self.assertEqual(db.session.scalars(p.comments_for(u1)).all(),
                         [c1, c2])

        # comments from a blocked user are hidden from the blocker
        u1.block(u3)
        db.session.commit()
        self.assertEqual(db.session.scalars(p.comments_for(u1)).all(), [c1])
        self.assertEqual(db.session.scalars(p.comments_for(u2)).all(),
                         [c1, c2])

        db.session.delete(c1)
        db.session.commit()
        self.assertEqual(p.comments_count(), 1)


if __name__ == '__main__':
    unittest.main(verbosity=2)
