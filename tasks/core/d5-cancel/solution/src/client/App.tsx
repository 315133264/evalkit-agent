import { useEffect, useMemo, useState, type FormEvent } from "react";

import type { Booking, Room } from "../shared/types";

const DEFAULT_DATE = "2026-11-16";

export default function App() {
  const [date, setDate] = useState(DEFAULT_DATE);
  const [showCancelled, setShowCancelled] = useState(false);
  const [rooms, setRooms] = useState<Room[]>([]);
  const [bookings, setBookings] = useState<Booking[]>([]);
  const [title, setTitle] = useState("");
  const [roomId, setRoomId] = useState("R1");
  const [startTime, setStartTime] = useState("10:00");
  const [endTime, setEndTime] = useState("11:00");
  const [attendees, setAttendees] = useState("1");
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");
  const [loading, setLoading] = useState(false);
  const [editingId, setEditingId] = useState<string | null>(null);

  const roomById = useMemo(() => {
    const map = new Map<string, Room>();
    for (const room of rooms) {
      map.set(room.id, room);
    }
    return map;
  }, [rooms]);

  useEffect(() => {
    fetch("/api/rooms")
      .then(async (response) => {
        if (!response.ok) {
          throw new Error("会议室加载失败");
        }
        setRooms((await response.json()) as Room[]);
      })
      .catch((reason: unknown) => {
        setError(reason instanceof Error ? reason.message : "会议室加载失败");
      });
  }, []);

  useEffect(() => {
    void loadBookings(date);
  }, [date, showCancelled]);

  async function loadBookings(value: string) {
    try {
      const params = new URLSearchParams({ date: value });
      if (showCancelled) {
        params.set("includeCancelled", "1");
      }
      const response = await fetch(`/api/bookings?${params.toString()}`);
      if (!response.ok) {
        const data = (await response.json().catch(() => ({}))) as { error?: string };
        throw new Error(data.error ?? "预约加载失败");
      }
      setBookings((await response.json()) as Booking[]);
    } catch (reason) {
      setBookings([]);
      setError(reason instanceof Error ? reason.message : "预约加载失败");
    }
  }

  function startEdit(booking: Booking) {
    setEditingId(booking.id);
    setTitle(booking.title);
    setRoomId(booking.roomId);
    setStartTime(booking.startTime);
    setEndTime(booking.endTime);
    setAttendees(String(booking.attendees));
    setError("");
    setSuccess("");
  }

  function cancelEdit() {
    setEditingId(null);
    setTitle("");
    setAttendees("1");
    setError("");
    setSuccess("");
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    setSuccess("");

    const cleanTitle = title.trim();
    const parsedAttendees = Number(attendees);
    const room = roomById.get(roomId);

    if (!cleanTitle) {
      setError("标题不能为空");
      return;
    }
    if (!room) {
      setError("请选择会议室");
      return;
    }
    if (!Number.isInteger(parsedAttendees) || parsedAttendees <= 0) {
      setError("参会人数必须是正整数");
      return;
    }
    if (parsedAttendees > room.capacity) {
      setError(`参会人数不能超过 ${room.name} 的容量 ${room.capacity}`);
      return;
    }
    if (endTime <= startTime) {
      setError("结束时间必须晚于开始时间");
      return;
    }

    setLoading(true);
    try {
      const response = await fetch(editingId ? `/api/bookings/${editingId}` : "/api/bookings", {
        method: editingId ? "PUT" : "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({
          title: cleanTitle,
          roomId,
          date,
          startTime,
          endTime,
          attendees: parsedAttendees
        })
      });
      const data = (await response.json().catch(() => ({}))) as { error?: string };
      if (!response.ok) {
        setError(data.error ?? (editingId ? "预约更新失败" : "预约创建失败"));
        await loadBookings(date);
        return;
      }
      setSuccess(editingId ? "预约已更新" : "预约已创建");
      setEditingId(null);
      setTitle("");
      await loadBookings(date);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "预约创建失败");
    } finally {
      setLoading(false);
    }
  }

  async function cancel(booking: Booking) {
    if (!window.confirm(`确定取消“${booking.title}”吗？`)) {
      return;
    }
    setError("");
    setSuccess("");
    try {
      const response = await fetch(`/api/bookings/${booking.id}`, { method: "DELETE" });
      const data = (await response.json().catch(() => ({}))) as { error?: string };
      if (!response.ok) {
        setError(data.error ?? "取消失败");
        return;
      }
      setSuccess("预约已取消");
      await loadBookings(date);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "取消失败");
    }
  }

  return (
    <main className="app">
      <header className="app-header">
        <div>
          <p className="eyebrow">小会</p>
          <h1>会议室预约</h1>
        </div>
        <label className="date-field">
          <span>日期</span>
          <input
            data-testid="date-input"
            type="date"
            value={date}
            onChange={(event) => {
              setError("");
              setSuccess("");
              setDate(event.target.value);
            }}
          />
        </label>
        <label className="toggle">
          <input
            data-testid="show-cancelled"
            type="checkbox"
            checked={showCancelled}
            onChange={(event) => setShowCancelled(event.target.checked)}
          />
          显示已取消
        </label>
      </header>

      <div className="layout">
        <section className="panel" aria-labelledby="rooms-heading">
          <div className="panel-heading">
            <h2 id="rooms-heading">会议室</h2>
            <span className="muted">3 间</span>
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
            <h2 id="bookings-heading">{date} 的预约</h2>
            <span className="muted">{bookings.length} 条</span>
          </div>
          <div className="booking-list" data-testid="booking-list">
            {bookings.length === 0 ? (
              <p className="empty">当天暂无预约</p>
            ) : (
              bookings.map((booking) => (
                <article className="booking-card" data-testid="booking-item" key={booking.id}>
                  <div className="booking-main">
                    <strong>{booking.title}</strong>
                    <span className="room-name">
                      {roomById.get(booking.roomId)?.name ?? booking.roomId}
                      {booking.status === "cancelled" ? " · 已取消" : ""}
                    </span>
                  </div>
                  <p className="booking-meta">
                    {booking.startTime}–{booking.endTime} · {booking.attendees} 人
                  </p>
                  {booking.status === "cancelled" ? (
                    <span className="cancelled-at">
                      取消于 {booking.cancelledAt?.slice(0, 16).replace("T", " ")}
                    </span>
                  ) : (
                    <div className="booking-actions">
                      <button
                        type="button"
                        className="ghost"
                        data-testid="edit-booking"
                        onClick={() => startEdit(booking)}
                      >
                        编辑
                      </button>
                      <button
                        type="button"
                        className="ghost"
                        data-testid="cancel-booking"
                        onClick={() => void cancel(booking)}
                      >
                        取消预约
                      </button>
                    </div>
                  )}
                </article>
              ))
            )}
          </div>
        </section>

        <section className="panel form-panel" aria-labelledby="form-heading">
          <div className="panel-heading">
            <h2 id="form-heading">{editingId ? "编辑预约" : "新建预约"}</h2>
          </div>
          <form className="booking-form" data-testid="booking-form" onSubmit={submit}>
            <label>
              标题
              <input
                data-testid="title-input"
                value={title}
                onChange={(event) => setTitle(event.target.value)}
                placeholder="例如：产品讨论"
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
            {success ? (
              <p className="message success" data-testid="success-message" role="status">
                {success}
              </p>
            ) : null}

            {editingId ? (
              <button type="button" className="ghost" data-testid="cancel-edit" onClick={cancelEdit}>
                取消编辑
              </button>
            ) : null}
            <button data-testid="submit-booking" type="submit" disabled={loading}>
              {loading ? "提交中…" : editingId ? "保存修改" : "提交预约"}
            </button>
          </form>
        </section>
      </div>
    </main>
  );
}
