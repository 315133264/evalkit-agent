export type Role = "admin" | "user";

export type User = {
  id: string;
  username: string;
  role: Role;
};

export type Room = {
  id: string;
  name: string;
  capacity: number;
};

export type Booking = {
  id: string;
  userId: string;
  roomId: string;
  roomName: string;
  title: string;
  date: string;
  startTime: string;
  endTime: string;
  attendees: number;
  status: "active" | "cancelled";
};

export type BookingPage = {
  items: Booking[];
  nextCursor: string | null;
};

export type AuditEvent = {
  id: string;
  action: string;
  actorId: string;
  bookingId: string | null;
  roomId: string | null;
  detail: string;
  createdAt: string;
};

export type Notification = {
  id: string;
  bookingId: string;
  event: string;
  status: "pending" | "sent";
  attempts: number;
  createdAt: string;
  sentAt: string | null;
};
