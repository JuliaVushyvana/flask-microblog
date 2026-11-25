from datetime import datetime, timezone
from hashlib import md5
from time import time
from typing import Optional
import sqlalchemy as sa
import sqlalchemy.orm as so
from werkzeug.security import generate_password_hash, check_password_hash
from flask_login import UserMixin
import jwt
from app import app, db, login

followers = sa.Table(
    'followers',
    db.metadata,
    sa.Column('follower_id', sa.Integer, sa.ForeignKey('user.id'),
              primary_key=True),
    sa.Column('followed_id', sa.Integer, sa.ForeignKey('user.id'),
              primary_key=True)
)

likes = sa.Table(
    'likes',
    db.metadata,
    sa.Column('user_id', sa.Integer, sa.ForeignKey('user.id'),
              primary_key=True),
    sa.Column('post_id', sa.Integer, sa.ForeignKey('post.id'),
              primary_key=True)
)

bookmarks = sa.Table(
    'bookmarks',
    db.metadata,
    sa.Column('user_id', sa.Integer, sa.ForeignKey('user.id'),
              primary_key=True),
    sa.Column('post_id', sa.Integer, sa.ForeignKey('post.id'),
              primary_key=True),
    sa.Column('timestamp', sa.DateTime, index=True,
              default=lambda: datetime.now(timezone.utc))
)

blocks = sa.Table(
    'blocks',
    db.metadata,
    sa.Column('blocker_id', sa.Integer, sa.ForeignKey('user.id'),
              primary_key=True),
    sa.Column('blocked_id', sa.Integer, sa.ForeignKey('user.id'),
              primary_key=True)
)

class User(UserMixin, db.Model):
    id: so.Mapped[int] = so.mapped_column(primary_key=True)
    username: so.Mapped[str] = so.mapped_column(sa.String(64), index=True,
                                                unique=True)
    email: so.Mapped[str] = so.mapped_column(sa.String(120), index=True,
                                             unique=True)
    password_hash: so.Mapped[Optional[str]] = so.mapped_column(sa.String(256))
    about_me: so.Mapped[Optional[str]] = so.mapped_column(sa.String(140))
    last_seen: so.Mapped[Optional[datetime]] = so.mapped_column(
        default=lambda: datetime.now(timezone.utc))

    posts: so.WriteOnlyMapped['Post'] = so.relationship(
        back_populates='author')
    comments: so.WriteOnlyMapped['Comment'] = so.relationship(
        back_populates='author')
    following: so.WriteOnlyMapped['User'] = so.relationship(
        secondary=followers, primaryjoin=(followers.c.follower_id == id),
        secondaryjoin=(followers.c.followed_id == id),
        back_populates='followers')
    followers: so.WriteOnlyMapped['User'] = so.relationship(
        secondary=followers, primaryjoin=(followers.c.followed_id == id),
        secondaryjoin=(followers.c.follower_id == id),
        back_populates='following')
    liked_posts: so.WriteOnlyMapped['Post'] = so.relationship(
        secondary=likes, back_populates='likers')
    saved_posts: so.WriteOnlyMapped['Post'] = so.relationship(
        secondary=bookmarks, back_populates='savers')
    blocked: so.WriteOnlyMapped['User'] = so.relationship(
        secondary=blocks, primaryjoin=(blocks.c.blocker_id == id),
        secondaryjoin=(blocks.c.blocked_id == id),
        back_populates='blocked_by')
    blocked_by: so.WriteOnlyMapped['User'] = so.relationship(
        secondary=blocks, primaryjoin=(blocks.c.blocked_id == id),
        secondaryjoin=(blocks.c.blocker_id == id),
        back_populates='blocked')

    def __repr__(self):
        return '<User {}>'.format(self.username)

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

    def avatar(self, size):
        digest = md5(self.email.lower().encode('utf-8')).hexdigest()
        return f'https://www.gravatar.com/avatar/{digest}?d=identicon&s={size}'

    def follow(self, user):
        if not self.is_following(user):
            self.following.add(user)

    def unfollow(self, user):
        if self.is_following(user):
            self.following.remove(user)

    def is_following(self, user):
        query = self.following.select().where(User.id == user.id)
        return db.session.scalar(query) is not None

    def followers_count(self):
        query = sa.select(sa.func.count()).select_from(
            self.followers.select().subquery())
        return db.session.scalar(query)

    def following_count(self):
        query = sa.select(sa.func.count()).select_from(
            self.following.select().subquery())
        return db.session.scalar(query)

    def following_posts(self):
        Author = so.aliased(User)
        Follower = so.aliased(User)
        return (
            sa.select(Post)
            .join(Post.author.of_type(Author))
            .join(Author.followers.of_type(Follower), isouter=True)
            .where(sa.or_(
                Follower.id == self.id,
                Author.id == self.id,
            ))
            .where(Author.id.not_in(self.hidden_user_ids()))
            .where(Post.published())
            .group_by(Post)
            .order_by(Post.timestamp.desc())
        )

    def like(self, post):
        if not self.has_liked(post):
            self.liked_posts.add(post)

    def unlike(self, post):
        if self.has_liked(post):
            self.liked_posts.remove(post)

    def has_liked(self, post):
        query = self.liked_posts.select().where(Post.id == post.id)
        return db.session.scalar(query) is not None

    def save_post(self, post):
        if not self.has_saved(post):
            self.saved_posts.add(post)

    def unsave_post(self, post):
        if self.has_saved(post):
            self.saved_posts.remove(post)

    def has_saved(self, post):
        query = self.saved_posts.select().where(Post.id == post.id)
        return db.session.scalar(query) is not None

    def saved_posts_query(self):
        return (
            sa.select(Post)
            .join(bookmarks, bookmarks.c.post_id == Post.id)
            .where(bookmarks.c.user_id == self.id)
            .where(Post.user_id.not_in(self.hidden_user_ids()))
            .order_by(bookmarks.c.timestamp.desc())
        )

    def block(self, user):
        if not self.is_blocking(user):
            self.blocked.add(user)
            self.unfollow(user)
            user.unfollow(self)

    def unblock(self, user):
        if self.is_blocking(user):
            self.blocked.remove(user)

    def is_blocking(self, user):
        query = self.blocked.select().where(User.id == user.id)
        return db.session.scalar(query) is not None

    def hidden_user_ids(self):
        # users this user blocked plus users who blocked this user
        return sa.union(
            sa.select(blocks.c.blocked_id).where(
                blocks.c.blocker_id == self.id),
            sa.select(blocks.c.blocker_id).where(
                blocks.c.blocked_id == self.id),
        )

    def get_reset_password_token(self, expires_in=600):
        return jwt.encode(
            {'reset_password': self.id, 'exp': time() + expires_in},
            app.config['SECRET_KEY'], algorithm='HS256')

    @staticmethod
    def verify_reset_password_token(token):
        try:
            id = jwt.decode(token, app.config['SECRET_KEY'],
                            algorithms=['HS256'])['reset_password']
        except:
            return
        return db.session.get(User, id)

@login.user_loader
def load_user(id):
    return db.session.get(User, int(id))

class Post(db.Model):
    id: so.Mapped[int] = so.mapped_column(primary_key=True)
    body: so.Mapped[str] = so.mapped_column(sa.String(140))
    timestamp: so.Mapped[datetime] = so.mapped_column(
        index=True, default=lambda: datetime.now(timezone.utc))
    user_id: so.Mapped[int] = so.mapped_column(sa.ForeignKey(User.id),
                                               index=True)
    edited_at: so.Mapped[Optional[datetime]] = so.mapped_column()
    # a draft is never shown to others; a post with a future timestamp is
    # scheduled and becomes visible on its own once that time has passed
    is_draft: so.Mapped[bool] = so.mapped_column(default=False,
                                                 server_default=sa.false())

    author: so.Mapped[User] = so.relationship(back_populates='posts')
    likers: so.WriteOnlyMapped[User] = so.relationship(
        secondary=likes, back_populates='liked_posts',
        passive_deletes=True)
    savers: so.WriteOnlyMapped[User] = so.relationship(
        secondary=bookmarks, back_populates='saved_posts',
        passive_deletes=True)
    comments: so.WriteOnlyMapped['Comment'] = so.relationship(
        back_populates='post', passive_deletes=True)

    def __repr__(self):
        return '<Post {}>'.format(self.body)

    @staticmethod
    def published():
        return sa.and_(sa.not_(Post.is_draft),
                       Post.timestamp <= datetime.now(timezone.utc))

    def is_published(self):
        # SQLite returns naive datetimes, all of which are stored in UTC
        timestamp = self.timestamp.replace(tzinfo=timezone.utc)
        return not self.is_draft and \
            timestamp <= datetime.now(timezone.utc)

    def likes_count(self):
        query = sa.select(sa.func.count()).select_from(
            self.likers.select().subquery())
        return db.session.scalar(query)

    def comments_count(self):
        query = sa.select(sa.func.count()).select_from(
            self.comments.select().subquery())
        return db.session.scalar(query)

    def comments_for(self, user):
        # oldest first, without comments from users blocked either way
        return (
            self.comments.select()
            .where(Comment.user_id.not_in(user.hidden_user_ids()))
            .order_by(Comment.timestamp)
        )

class Comment(db.Model):
    id: so.Mapped[int] = so.mapped_column(primary_key=True)
    body: so.Mapped[str] = so.mapped_column(sa.String(140))
    timestamp: so.Mapped[datetime] = so.mapped_column(
        index=True, default=lambda: datetime.now(timezone.utc))
    user_id: so.Mapped[int] = so.mapped_column(sa.ForeignKey(User.id),
                                               index=True)
    post_id: so.Mapped[int] = so.mapped_column(sa.ForeignKey(Post.id),
                                               index=True)

    author: so.Mapped[User] = so.relationship(back_populates='comments')
    post: so.Mapped[Post] = so.relationship(back_populates='comments')

    def __repr__(self):
        return '<Comment {}>'.format(self.body)
