from datetime import datetime, timezone
from urllib.parse import urlsplit
from flask import render_template, flash, redirect, url_for, request, \
    abort
from flask_login import current_user, login_user, logout_user, login_required
import sqlalchemy as sa
from app import app, db
from app.forms import LoginForm, RegistrationForm, EditProfileForm, \
    EmptyForm, PostForm, EditPostForm, CommentForm, \
    ResetPasswordRequestForm, ResetPasswordForm
from app.models import User, Post, Comment, likes, bookmarks
from app.email import send_password_reset_email

@app.before_request
def before_request():
    if current_user.is_authenticated:
        current_user.last_seen = datetime.now(timezone.utc)
        db.session.commit()

@app.context_processor
def inject_empty_form():
    # used by _post.html for the like/save/delete buttons
    return {'empty_form': EmptyForm()}

def redirect_back():
    target = request.referrer
    if not target or urlsplit(target).netloc != request.host:
        target = url_for('index')
    return redirect(target)

@app.route('/', methods=['GET', 'POST'])
@app.route('/index', methods=['GET', 'POST'])
@login_required
def index():
    form = PostForm()
    if form.validate_on_submit():
        post = Post(body=form.post.data, author=current_user)
        publish_at = form.publish_at_utc()
        if publish_at:
            post.timestamp = publish_at
        if form.save_draft.data:
            post.is_draft = True
            flash('Your post has been saved as a draft.')
        elif publish_at:
            flash('Your post has been scheduled.')
        else:
            flash('Your post is now live!')
        db.session.add(post)
        db.session.commit()
        if post.is_draft or publish_at:
            return redirect(url_for('drafts'))
        return redirect(url_for('index'))
    page = request.args.get('page', 1, type=int)
    posts = db.paginate(current_user.following_posts(), page=page,
                        per_page=app.config['POSTS_PER_PAGE'], error_out=False)
    next_url = url_for('index', page=posts.next_num) \
        if posts.has_next else None
    prev_url = url_for('index', page=posts.prev_num) \
        if posts.has_prev else None
    return render_template('index.html', title='Home', form=form,
                           posts=posts.items, next_url=next_url,
                           prev_url=prev_url)

@app.route('/explore')
@login_required
def explore():
    page = request.args.get('page', 1, type=int)
    query = sa.select(Post).where(
        Post.user_id.not_in(current_user.hidden_user_ids()),
        Post.published()).order_by(Post.timestamp.desc())
    posts = db.paginate(query, page=page,
                        per_page=app.config['POSTS_PER_PAGE'], error_out=False)
    next_url = url_for('explore', page=posts.next_num) \
        if posts.has_next else None
    prev_url = url_for('explore', page=posts.prev_num) \
        if posts.has_prev else None
    return render_template("index.html", title='Explore', posts=posts.items,
                           next_url=next_url, prev_url=prev_url)

@app.route('/login', methods=['GET', 'POST'])
def login():
    if current_user.is_authenticated:
        return redirect(url_for('index'))
    form = LoginForm()
    if form.validate_on_submit():
        user = db.session.scalar(
            sa.select(User).where(User.username == form.username.data))
        if user is None or not user.check_password(form.password.data):
            flash('Invalid username or password')
            return redirect(url_for('login'))
        login_user(user, remember=form.remember_me.data)
        next_page = request.args.get('next')
        if not next_page or urlsplit(next_page).netloc != '':
            next_page = url_for('index')
        return redirect(next_page)
    return render_template('login.html', title='Sign In', form=form)

@app.route('/logout')
def logout():
    logout_user()
    return redirect(url_for('index'))

@app.route('/register', methods=['GET', 'POST'])
def register():
    if current_user.is_authenticated:
        return redirect(url_for('index'))
    form = RegistrationForm()
    if form.validate_on_submit():
        user = User(username=form.username.data, email=form.email.data)
        user.set_password(form.password.data)
        db.session.add(user)
        db.session.commit()
        flash('Congratulations, you are now a registered user!')
        return redirect(url_for('login'))
    return render_template('register.html', title='Register', form=form)

@app.route('/reset_password_request', methods=['GET', 'POST'])
def reset_password_request():
    if current_user.is_authenticated:
        return redirect(url_for('index'))
    form = ResetPasswordRequestForm()
    if form.validate_on_submit():
        user = db.session.scalar(
            sa.select(User).where(User.email == form.email.data))
        if user:
            send_password_reset_email(user)
        flash('Check your email for the instructions to reset your password')
        return redirect(url_for('login'))
    return render_template('reset_password_request.html',
                           title='Reset Password', form=form)

@app.route('/reset_password/<token>', methods=['GET', 'POST'])
def reset_password(token):
    if current_user.is_authenticated:
        return redirect(url_for('index'))
    user = User.verify_reset_password_token(token)
    if not user:
        return redirect(url_for('index'))
    form = ResetPasswordForm()
    if form.validate_on_submit():
        user.set_password(form.password.data)
        db.session.commit()
        flash('Your password has been reset.')
        return redirect(url_for('login'))
    return render_template('reset_password.html', form=form)

@app.route('/user/<username>')
@login_required
def user(username):
    user = db.first_or_404(sa.select(User).where(User.username == username))
    page = request.args.get('page', 1, type=int)
    query = user.posts.select().where(Post.published()).order_by(
        Post.timestamp.desc())
    if user != current_user and (current_user.is_blocking(user) or
                                 user.is_blocking(current_user)):
        query = query.where(sa.false())
    posts = db.paginate(query, page=page,
                        per_page=app.config['POSTS_PER_PAGE'],
                        error_out=False)
    next_url = url_for('user', username=user.username, page=posts.next_num) \
        if posts.has_next else None
    prev_url = url_for('user', username=user.username, page=posts.prev_num) \
        if posts.has_prev else None
    form = EmptyForm()
    return render_template('user.html', user=user, posts=posts.items,
                           next_url=next_url, prev_url=prev_url, form=form)

@app.route('/edit_profile', methods=['GET', 'POST'])
@login_required
def edit_profile():
    form = EditProfileForm(current_user.username)
    if form.validate_on_submit():
        current_user.username = form.username.data
        current_user.about_me = form.about_me.data
        db.session.commit()
        flash('Your changes have been saved.')
        return redirect(url_for('edit_profile'))
    elif request.method == 'GET':
        form.username.data = current_user.username
        form.about_me.data = current_user.about_me
    return render_template('edit_profile.html', title='Edit Profile',
                           form=form)

@app.route('/follow/<username>', methods=['POST'])
@login_required
def follow(username):
    form = EmptyForm()
    if form.validate_on_submit():
        user = db.session.scalar(
            sa.select(User).where(User.username == username))
        if user is None:
            flash(f'User {username} not found.')
            return redirect(url_for('index'))
        if user == current_user:
            flash('You cannot follow yourself!')
            return redirect(url_for('user', username=username))
        if current_user.is_blocking(user) or user.is_blocking(current_user):
            flash(f'You cannot follow {username}.')
            return redirect(url_for('user', username=username))
        current_user.follow(user)
        db.session.commit()
        flash(f'You are following {username}!')
        return redirect(url_for('user', username=username))
    else:
        return redirect(url_for('index'))

@app.route('/unfollow/<username>', methods=['POST'])
@login_required
def unfollow(username):
    form = EmptyForm()
    if form.validate_on_submit():
        user = db.session.scalar(
            sa.select(User).where(User.username == username))
        if user is None:
            flash(f'User {username} not found.')
            return redirect(url_for('index'))
        if user == current_user:
            flash('You cannot unfollow yourself!')
            return redirect(url_for('user', username=username))
        current_user.unfollow(user)
        db.session.commit()
        flash(f'You are not following {username}.')
        return redirect(url_for('user', username=username))
    else:
        return redirect(url_for('index'))

@app.route('/post/<int:id>/edit', methods=['GET', 'POST'])
@login_required
def edit_post(id):
    post = db.get_or_404(Post, id)
    if post.author != current_user:
        abort(403)
    form = EditPostForm()
    if form.validate_on_submit():
        post.body = form.post.data
        if post.is_published():
            post.edited_at = datetime.now(timezone.utc)
            db.session.commit()
            flash('Your post has been updated.')
            return redirect(url_for('user', username=current_user.username))
        db.session.commit()
        flash('Your post has been updated.')
        return redirect(url_for('drafts'))
    elif request.method == 'GET':
        form.post.data = post.body
    return render_template('edit_post.html', title='Edit Post', form=form)

@app.route('/post/<int:id>/delete', methods=['POST'])
@login_required
def delete_post(id):
    form = EmptyForm()
    if form.validate_on_submit():
        post = db.get_or_404(Post, id)
        if post.author != current_user:
            abort(403)
        db.session.execute(likes.delete().where(likes.c.post_id == post.id))
        db.session.execute(
            sa.delete(Comment).where(Comment.post_id == post.id))
        db.session.execute(
            bookmarks.delete().where(bookmarks.c.post_id == post.id))
        db.session.delete(post)
        db.session.commit()
        flash('Your post has been deleted.')
        # the page of a deleted post no longer exists, so don't go back to it
        if request.referrer and \
                urlsplit(request.referrer).path == url_for('post', id=id):
            return redirect(url_for('user', username=current_user.username))
    return redirect_back()

@app.route('/post/<int:id>/like', methods=['POST'])
@login_required
def like(id):
    form = EmptyForm()
    if form.validate_on_submit():
        post = db.get_or_404(Post, id)
        if not post.is_published() and post.author != current_user:
            abort(404)
        if current_user.has_liked(post):
            current_user.unlike(post)
        else:
            current_user.like(post)
        db.session.commit()
    return redirect_back()

@app.route('/post/<int:id>/save', methods=['POST'])
@login_required
def save(id):
    form = EmptyForm()
    if form.validate_on_submit():
        post = db.get_or_404(Post, id)
        if not post.is_published() and post.author != current_user:
            abort(404)
        if current_user.has_saved(post):
            current_user.unsave_post(post)
            flash('Post removed from your saved list.')
        else:
            current_user.save_post(post)
            flash('Post saved.')
        db.session.commit()
    return redirect_back()

@app.route('/saved')
@login_required
def saved():
    page = request.args.get('page', 1, type=int)
    posts = db.paginate(current_user.saved_posts_query(), page=page,
                        per_page=app.config['POSTS_PER_PAGE'], error_out=False)
    next_url = url_for('saved', page=posts.next_num) \
        if posts.has_next else None
    prev_url = url_for('saved', page=posts.prev_num) \
        if posts.has_prev else None
    return render_template('index.html', title='Saved', posts=posts.items,
                           next_url=next_url, prev_url=prev_url)

@app.route('/block/<username>', methods=['POST'])
@login_required
def block(username):
    form = EmptyForm()
    if form.validate_on_submit():
        user = db.session.scalar(
            sa.select(User).where(User.username == username))
        if user is None:
            flash(f'User {username} not found.')
            return redirect(url_for('index'))
        if user == current_user:
            flash('You cannot block yourself!')
            return redirect(url_for('user', username=username))
        current_user.block(user)
        db.session.commit()
        flash(f'You have blocked {username}.')
        return redirect(url_for('user', username=username))
    else:
        return redirect(url_for('index'))

@app.route('/unblock/<username>', methods=['POST'])
@login_required
def unblock(username):
    form = EmptyForm()
    if form.validate_on_submit():
        user = db.session.scalar(
            sa.select(User).where(User.username == username))
        if user is None:
            flash(f'User {username} not found.')
            return redirect(url_for('index'))
        current_user.unblock(user)
        db.session.commit()
        flash(f'You have unblocked {username}.')
        return redirect_back()
    else:
        return redirect(url_for('index'))

@app.route('/blocked')
@login_required
def blocked():
    users = db.session.scalars(
        current_user.blocked.select().order_by(User.username)).all()
    return render_template('blocked.html', title='Blocked Users', users=users)


@app.route('/drafts')
@login_required
def drafts():
    query = current_user.posts.select().where(
        sa.not_(Post.published())).order_by(Post.timestamp)
    posts = db.session.scalars(query).all()
    return render_template('drafts.html', title='Drafts & Scheduled',
                           posts=posts)

@app.route('/post/<int:id>/publish', methods=['POST'])
@login_required
def publish_post(id):
    form = EmptyForm()
    if form.validate_on_submit():
        post = db.get_or_404(Post, id)
        if post.author != current_user:
            abort(403)
        post.is_draft = False
        post.timestamp = datetime.now(timezone.utc)
        db.session.commit()
        flash('Your post is now live!')
    return redirect(url_for('drafts'))


@app.route('/post/<int:id>', methods=['GET', 'POST'])
@login_required
def post(id):
    post = db.get_or_404(Post, id)
    # drafts, scheduled posts and posts of blocked users are not reachable
    if post.author != current_user and (
            not post.is_published() or
            current_user.is_blocking(post.author) or
            post.author.is_blocking(current_user)):
        abort(404)
    form = CommentForm()
    if form.validate_on_submit():
        comment = Comment(body=form.body.data, author=current_user, post=post)
        db.session.add(comment)
        db.session.commit()
        flash('Your comment has been added.')
        return redirect(url_for('post', id=post.id))
    comments = db.session.scalars(post.comments_for(current_user)).all()
    return render_template('post.html', title='Post', post=post, form=form,
                           comments=comments)

@app.route('/comment/<int:id>/delete', methods=['POST'])
@login_required
def delete_comment(id):
    form = EmptyForm()
    comment = db.get_or_404(Comment, id)
    if form.validate_on_submit():
        # the comment's author and the post's author may remove a comment
        if current_user not in (comment.author, comment.post.author):
            abort(403)
        db.session.delete(comment)
        db.session.commit()
        flash('The comment has been deleted.')
    return redirect(url_for('post', id=comment.post_id))
