export type OrderItemInput = { sku: string; qty: number };

export type SkuRow = {
  sku: string;
  name: string;
  stock: number;
  reserved: number;
  price: number;
};

export type OrderRow = {
  id: string;
  status: "created" | "paid" | "cancelled";
  total: number;
  created_at: string;
  paid_at: string | null;
  cancelled_at: string | null;
};

export type OrderItemRow = {
  order_id: string;
  sku: string;
  name: string;
  qty: number;
  unit_price: number;
};

export type RefundRow = {
  id: string;
  order_id: string;
  amount: number;
  status: string;
  created_at: string;
};
