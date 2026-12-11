"""对 AnyRouter 账号查询今日记录，并在尚未签到时提交一次。"""

import json
import os
import sys
from http.client import HTTPException, HTTPSConnection
from http.cookies import CookieError, SimpleCookie


def load_accounts():
	if token := os.getenv('ANYROUTER_CHECKIN_TOKEN', '').strip():
		return [{'token': token}]
	raw = os.getenv('ANYROUTER_ACCOUNTS', '').strip()
	if not raw:
		raise ValueError('请设置 ANYROUTER_CHECKIN_TOKEN 或 ANYROUTER_ACCOUNTS。')
	try:
		accounts = json.loads(raw)
	except ValueError:
		raise ValueError('ANYROUTER_ACCOUNTS 需要是 JSON 数组。') from None
	if not isinstance(accounts, list) or not all(isinstance(item, dict) for item in accounts):
		raise ValueError('ANYROUTER_ACCOUNTS 需要是账号对象组成的数组。')
	selected = [item for item in accounts if item.get('provider', 'anyrouter') == 'anyrouter']
	if not selected:
		raise ValueError('配置中缺少 AnyRouter 账号。')
	return selected


def auth_headers(account):
	token = account.get('token')
	if isinstance(token, str) and token.strip():
		token = token.strip()
		if not token.isascii() or not token.isprintable() or ' ' in token or token.startswith('sk-'):
			raise ValueError('请填写 AnyRouter 个人访问令牌。')
		return {'Authorization': f'Bearer {token}'}

	cookies = account.get('cookies')
	if isinstance(cookies, str):
		try:
			cookies = {key: value.value for key, value in SimpleCookie(cookies).items()}
		except CookieError:
			raise ValueError('账号的 Cookie 格式有误。') from None
	session = cookies.get('session') if isinstance(cookies, dict) else None
	user_id = str(account.get('api_user', ''))
	if not isinstance(session, str) or not session or not user_id.isascii() or not user_id.isdecimal():
		raise ValueError('请配置个人访问令牌，或同时配置 session 和数字用户 ID。')
	if not session.isascii() or not session.isprintable() or any(c in session for c in ';, '):
		raise ValueError('账号的 session 格式有误。')
	return {'Cookie': f'session={session}', 'New-Api-User': user_id}


def request(method, auth):
	client = HTTPSConnection('anyrouter.top', timeout=25)
	headers = {'Accept': 'application/json', 'User-Agent': 'AnyRouter-Checkin/1.0', **auth}
	try:
		client.request(method, '/api/user/checkin', headers=headers)
		response = client.getresponse()
		if response.status in (401, 403):
			raise ValueError(f'HTTP {response.status}，请检查账号授权和站点访问要求。')
		if response.status != 200:
			raise ValueError(f'签到接口返回 HTTP {response.status}。')
		limit = 512 * 1024
		body = response.read(limit + 1)
		if len(body) > limit:
			raise ValueError('签到响应超过大小限制。')
		try:
			payload = json.loads(body)
		except (ValueError, RecursionError):
			if not body.strip():
				raise ValueError('HTTP 200，签到接口返回了空响应。') from None
			prefix = body[:16384].lstrip().lower()
			if prefix.startswith(b'<') or response.headers.get_content_type() == 'text/html':
				markers = (b'challenge-platform', b'acw_sc__', b'cdn_sec_tc', b'captcha', b'verify you are human')
				if any(marker in prefix for marker in markers):
					raise ValueError('AnyRouter 返回了浏览器安全验证页。') from None
				raise ValueError('HTTP 200，签到接口返回了网页，无法读取签到记录。') from None
			raise ValueError('HTTP 200，签到响应正文无法解析为 JSON。') from None
	except (OSError, HTTPException):
		raise ValueError('连接签到接口失败，请稍后查看当日签到记录。') from None
	finally:
		client.close()
	if not isinstance(payload, dict) or payload.get('success') is not True:
		raise ValueError('站点拒绝了请求，请在 AnyRouter 检查签到开关、授权或验证提示。')
	return payload.get('data')


def checked_in_today(auth):
	data = request('GET', auth)
	if not isinstance(data, dict) or data.get('enabled') is not True:
		raise ValueError('站点未确认该账号已开启签到。')
	stats = data.get('stats')
	if not isinstance(stats, dict) or not isinstance(stats.get('checked_in_today'), bool):
		raise ValueError('站点未返回明确的今日签到状态。')
	return stats['checked_in_today']


def check_in(account):
	auth = auth_headers(account)
	try:
		already_checked = checked_in_today(auth)
	except ValueError as error:
		method = '个人访问令牌' if 'Authorization' in auth else 'session'
		raise ValueError(f'签到前查询失败（{method}）。{error}') from None
	if already_checked:
		return '今日已签到。'
	request('POST', auth)
	if not checked_in_today(auth):
		raise ValueError('已提交一次，但站点尚未确认今日签到。')
	return '签到成功，已核实今日记录。'


def main():
	try:
		accounts = load_accounts()
	except ValueError as error:
		print(f'::error::{error}', file=sys.stderr)
		return 1
	failed = False
	for number, account in enumerate(accounts, 1):
		try:
			print(f'账号 {number}，{check_in(account)}')
		except ValueError as error:
			print(f'::error::账号 {number}，{error}', file=sys.stderr)
			failed = True
	return int(failed)


if __name__ == '__main__':
	sys.exit(main())
