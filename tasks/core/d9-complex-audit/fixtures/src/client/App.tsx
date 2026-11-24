import { useEffect, useState, type FormEvent } from "react";

import Admin from "./Admin";
import { api, clearToken, getToken, setToken } from "./api";
import type { Booking, BookingPage, Room, User } from "../shared/types";

const DEFAULT_DATE = "2026-11-16";

export default function App() {
  const [user, setUser] = useState<User | null>(null);
  const [username, setUsername] = useState("alice");
  const [password, setPassword] = useState("password");
  const [authError, setAuthError] = useState("");

  const [rooms, setRooms] = useState<Room[]>([]);
  const [date, setDate] = useState(DEFAULT_DATE);
  const [searchInput, setSearchInput] = useState("");
  const [q, setQ] = useState("");
  const [cursor, setCursor] = useState("");
  const [page, setPage] = useState<BookingPage>({ items: [], nextCursor: null });
  const [title, setTitle] = useState("");
  const [roomId, setRoomId] = useState("R1");
  const [startTime, setStartTime] = useState("10:00");
  const [endTime, setEndTime] = useState("11:00");
  const [attendees, setAttendees] = useState("1");
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (!getToken()) {
      return;
    }
    api<User>("/api/me")
      .then(setUser)
      .catch(() => clearToken());
  }, []);

  useEffect(() => {
    if (!user) {
      return;
    }
    api<Room[]>("/api/rooms").then(setRooms).catch((reason) => setError(String(reason)));
  }, [user]);

  useEffect(() => {
    if (!user) {
      return;
    }
    const params = new URLSearchParams({ date, limit: "5" });
    if (q) {
      params.set("q", q);
    }
    if (cursor) {
      params.set("cursor", cursor);
    }
    api<BookingPage>(`/api/bookings?${params.toString()}`)
      .then((data) => {
        setPage(data);
        setError("");
      })
      .catch((reason) => setError(reason instanceof Error ? reason.message : "预约加载失败"));
  }, [user, date, q, cursor]);

  async function login(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setAuthError("");
    try {
      const result = await api<{ token: string; user: User }>("/api/login", {
        method: "POST",
        body: JSON.stringify({ username, password })
      });
      setToken(result.token);
      setUser(result.user);
    } catch (reason) {
      setAuthError(reason instanceof Error ? reason.message : "登录失败");
    }
  }

  async function logout() {
    try {
      await api("/api/logout", { method: "POST" });
    } catch {
      // best effort
    }
    clearToken();
    setUser(null);
    setPage({ items: [], nextCursor: null });
  }

  async function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setMessage("");
    setError("");
    setSaving(true);
    try {
      await api("/api/bookings", {
        method: "POST",
        body: JSON.stringify({
          title,
          roomId,
          date,
          startTime,
          endTime,
          attendees: Number(attendees)
        })
      });
      setMessage("预约已创建");
      setTitle("");
      setCursor("");
      const refreshed = await api<BookingPage>(
        `/api/bookings?${new URLSearchParams({ date, limit: "5" }).toString()}`
      );
      setPage(refreshed);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "预约创建失败");
    } finally {
      setSaving(false);
    }
  }

  async function cancel(booking: Booking) {
    setMessage("");
    setError("");
    try {
      await api(`/api/bookings/${booking.id}`, { method: "DELETE" });
      setMessage("预约已取消");
      const params = new URLSearchParams({ date, limit: "5" });
      if (q) {
        params.set("q", q);
      }
      setPage(await api<BookingPage>(`/api/bookings?${params.toString()}`));
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "取消失败");
    }
  }

  if (!user) {
    return (
      <main className="app login-page">
        <header className="app-header">
          <div>
            <p className="eyebrow">小会</p>
            <h1>团队预约系统</h1>
          </div>
        </header>
        <section className="panel login-panel">
          <h2>登录</h2>
          <form className="booking-form" data-testid="login-form" onSubmit={login}>
            <label>
              用户名
              <input
                data-testid="username-input"
                value={username}
                onChange={(event) => setUsername(event.target.value)}
              />
            </label>
            <label>
              密码
              <input
                data-testid="password-input"
                type="password"
                value={password}
                onChange={(event) => setPassword(event.target.value)}
              />
            </label>
            {authError ? (
              <p className="message error" data-testid="login-error" role="alert">
                {authError}
              </p>
            ) : null}
            <button data-testid="login-submit" type="submit">
              登录
            </button>
          </form>
          <p className="muted">测试账号：alice / bob / admin，密码均为 password。</p>
        </section>
      </main>
    );
  }

  return (
    <main className="app">
      <header className="app-header">
        <div>
          <p className="eyebrow">小会</p>
          <h1>团队预约系统</h1>
        </div>
        <div className="user-box">
          <span data-testid="current-user">{user.username}（{user.role}）</span>
          <button type="button" className="ghost" data-testid="logout-button" onClick={() => void logout()}>
            退出
          </button>
        </div>
      </header>

      <div className="layout">
        <section className="panel" aria-labelledby="rooms-heading">
          <div className="panel-heading">
            <h2 id="rooms-heading">会议室</h2>
            <span className="muted">{rooms.length} 间</span>
          </div>
          <div className="room-list" data-testid="room-list">
            {rooms.map((room) => (
              <article className="room-card" key={room.id}>
                <div>
                  <strong>{room.name}</strong>
                  <p className="muted">{room.id}</p>
                </div>
                <span className="capacity">{room.capacity} 人</span>
              </article>
            ))}
          </div>
        </section>

        <section className="panel" aria-labelledby="bookings-heading">
          <div className="panel-heading">
            <h2 id="bookings-heading">预约</h2>
            <span className="muted">{page.items.length} 条</span>
          </div>
          <form
            className="search-form"
            onSubmit={(event) => {
              event.preventDefault();
              setCursor("");
              setQ(searchInput.trim());
            }}
          >
            <input
              data-testid="search-input"
              value={searchInput}
              onChange={(event) => setSearchInput(event.target.value)}
              placeholder="搜索标题"
            />
            <button data-testid="search-button" type="submit">
              搜索
            </button>
          </form>
          <div className="booking-list" data-testid="booking-list">
            {page.items.length === 0 ? (
              <p className="empty">当天暂无预约</p>
            ) : (
              page.items.map((booking) => (
                <article className="booking-card" data-testid="booking-item" key={booking.id}>
                  <div className="booking-main">
                    <strong>{booking.title}</strong>
                    <span className="room-name">{booking.roomName}</span>
                  </div>
                  <p className="booking-meta">
                    {booking.startTime}–{booking.endTime} · {booking.attendees} 人
                  </p>
                  {user.role === "admin" || booking.userId === user.id ? (
                    <button
                      type="button"
                      className="ghost"
                      data-testid="cancel-booking"
                      onClick={() => void cancel(booking)}
                    >
                      取消
                    </button>
                  ) : null}
                </article>
              ))
            )}
          </div>
          <div className="pager">
            <button type="button" className="ghost" data-testid="prev-page" onClick={() => setCursor("")}>
              首页
            </button>
            <button
              type="button"
              className="ghost"
              data-testid="next-page"
              disabled={!page.nextCursor}
              onClick={() => setCursor(page.nextCursor ?? "")}
            >
              下一页
            </button>
          </div>
        </section>

        <section className="panel form-panel" aria-labelledby="form-heading">
          <div className="panel-heading">
            <h2 id="form-heading">新建预约</h2>
            <input
              className="date-input"
              data-testid="date-input"
              type="date"
              value={date}
              onChange={(event) => {
                setCursor("");
                setDate(event.target.value);
              }}
            />
          </div>
          <form className="booking-form" data-testid="booking-form" onSubmit={create}>
            <label>
              标题
              <input
                data-testid="title-input"
                value={title}
                onChange={(event) => setTitle(event.target.value)}
              />
            </label>
            <label>
              会议室
              <select
                data-testid="room-select"
                value={roomId}
                onChange={(event) => setRoomId(event.target.value)}
              >
                {rooms.map((room) => (
                  <option value={room.id} key={room.id}>
                    {room.name} · {room.capacity} 人
                  </option>
                ))}
              </select>
            </label>
            <div className="time-grid">
              <label>
                开始
                <input
                  data-testid="start-input"
                  type="time"
                  value={startTime}
                  onChange={(event) => setStartTime(event.target.value)}
                />
              </label>
              <label>
                结束
                <input
                  data-testid="end-input"
                  type="time"
                  value={endTime}
                  onChange={(event) => setEndTime(event.target.value)}
                />
              </label>
            </div>
            <label>
              参会人数
              <input
                data-testid="attendees-input"
                type="number"
                min={1}
                value={attendees}
                onChange={(event) => setAttendees(event.target.value)}
              />
            </label>
            {error ? (
              <p className="message error" data-testid="error-message" role="alert">
                {error}
              </p>
            ) : null}
            {message ? (
              <p className="message success" data-testid="success-message" role="status">
                {message}
              </p>
            ) : null}
            <button data-testid="submit-booking" type="submit" disabled={saving}>
              {saving ? "提交中…" : "提交预约"}
            </button>
          </form>
        </section>
      </div>

      {user.role === "admin" ? <Admin /> : null}
    </main>
  );
}
