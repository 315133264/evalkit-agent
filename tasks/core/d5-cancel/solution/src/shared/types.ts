export type Room = {
  id: string;
  name: string;
  capacity: number;
};

export type Booking = {
  id: string;
  roomId: string;
  title: string;
  date: string;
  startTime: string;
  endTime: string;
  attendees: number;
  status: "active" | "cancelled";
  cancelledAt: string | null;
};
