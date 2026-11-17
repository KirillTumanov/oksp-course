import http from 'k6/http';
import exec from 'k6/execution';
import { check } from 'k6';
import { Rate, Trend } from 'k6/metrics';

const BASE_URL = __ENV.BASE_URL || 'http://127.0.0.1:8000';
const MODE = __ENV.MODE || 'mixed';
const RATE = Number(__ENV.RATE || 1);
const DURATION = __ENV.DURATION || '30s';

const loadDuration = new Trend('load_duration', true);
const loadErrors = new Rate('load_errors');

const EXPECT_200 = http.expectedStatuses(200);
const EXPECT_CREATE = http.expectedStatuses(201, 409);
const EXPECT_CANCEL = http.expectedStatuses(200, 409);

const scenario = {
  executor: 'constant-arrival-rate',
  rate: RATE,
  timeUnit: '1s',
  duration: DURATION,
  preAllocatedVUs: Math.max(10, RATE * 2),
  maxVUs: Math.max(50, RATE * 10),
};

export const options = {
  scenarios:
    MODE === 'summary'
      ? {
          summary: {
            ...scenario,
            exec: 'summaryScenario',
          },
        }
      : {
          mixed: {
            ...scenario,
            exec: 'mixedScenario',
          },
        },

  thresholds: {
    load_duration: ['p(95)<500'],
    load_errors: ['rate<0.01'],
  },
};

function authParams(
  data,
  extraTags = {},
  responseCallback = EXPECT_200
) {
  return {
    headers: {
      Cookie: `session=${data.session}`,
    },
    tags: extraTags,
    responseCallback,
  };
}

function recordResponse(res, expectedStatuses) {
  const ok = check(res, {
    'status is expected': (r) => expectedStatuses.includes(r.status),
  });

  loadDuration.add(res.timings.duration);
  loadErrors.add(!ok);

  return res;
}

function randomItem(items) {
  return items[Math.floor(Math.random() * items.length)];
}

export function setup() {
  // Авторизация выполняется один раз до начала нагрузки.
  const login = http.post(`${BASE_URL}/login`, {
    username: __ENV.APP_USER || 'demo',
    password: __ENV.APP_PASSWORD || 'demo',
  });

  if (login.status !== 200) {
    throw new Error(`Login failed: HTTP ${login.status}`);
  }

  const cookies = login.cookies;

  if (!cookies.session || cookies.session.length === 0) {
    throw new Error('Session cookie was not returned by /login');
  }

  const session = cookies.session[0].value;

  const auth = {
    headers: {
      Cookie: `session=${session}`,
    },
  };

  // Получаем услуги заранее, до основной нагрузки.
  const servicesResponse = http.get(
    `${BASE_URL}/api/services`,
    auth
  );

  if (servicesResponse.status !== 200) {
    throw new Error(
      `Cannot load services: HTTP ${servicesResponse.status}`
    );
  }

  const services = servicesResponse.json();

  if (!services || services.length === 0) {
    throw new Error('No services found');
  }

  const serviceIds = services.map((service) => service.id);

  // Собираем доступные пары service_id + slot_id заранее,
  // чтобы POST /api/appointments оставался одной операцией нагрузки.
  const slotChoices = [];

  for (const serviceId of serviceIds) {
    const response = http.get(
      `${BASE_URL}/api/slots?service_id=${serviceId}`,
      auth
    );

    if (response.status !== 200) {
      continue;
    }

    const slots = response.json();

    for (const slot of slots) {
      slotChoices.push({
        serviceId,
        slotId: slot.id,
      });
    }
  }

  if (slotChoices.length === 0) {
    throw new Error('No available slots found');
  }

  // Получаем ID записей заранее для карточки и отмены.
  const appointmentsResponse = http.get(
    `${BASE_URL}/api/appointments?page=1&size=100`,
    auth
  );

  if (appointmentsResponse.status !== 200) {
    throw new Error(
      `Cannot load appointments: HTTP ${appointmentsResponse.status}`
    );
  }

  const appointments = appointmentsResponse.json().items || [];
  const appointmentIds = appointments.map((item) => item.id);

  if (appointmentIds.length === 0) {
    throw new Error('No appointments found');
  }

  return {
    session,
    serviceIds,
    slotChoices,
    appointmentIds,
  };
}

export function mixedScenario(data) {
  const bucket = exec.scenario.iterationInTest % 20;

  // 25 % — GET /api/appointments
  if (bucket < 5) {
    const res = http.get(
      `${BASE_URL}/api/appointments?page=1&size=20`,
      authParams(
        data,
        { operation: 'appointments' },
        EXPECT_200
      )
    );

    recordResponse(res, [200]);
    return;
  }

  // 25 % — GET /api/slots
  if (bucket < 10) {
    const serviceId = randomItem(data.serviceIds);

    const res = http.get(
      `${BASE_URL}/api/slots?service_id=${serviceId}`,
      authParams(
        data,
        { operation: 'slots' },
        EXPECT_200
      )
    );

    recordResponse(res, [200]);
    return;
  }

  // 10 % — GET /api/services
  if (bucket < 12) {
    const res = http.get(
      `${BASE_URL}/api/services`,
      authParams(
        data,
        { operation: 'services' },
        EXPECT_200
      )
    );

    recordResponse(res, [200]);
    return;
  }

  // 10 % — GET /api/appointments/{id}
  if (bucket < 14) {
    const appointmentId = randomItem(data.appointmentIds);

    const res = http.get(
      `${BASE_URL}/api/appointments/${appointmentId}`,
      authParams(
        data,
        { operation: 'appointment_detail' },
        EXPECT_200
      )
    );

    recordResponse(res, [200]);
    return;
  }

  // 15 % — POST /api/appointments
  if (bucket < 17) {
    const choice = randomItem(data.slotChoices);

    const res = http.post(
      `${BASE_URL}/api/appointments`,
      {
        slot_id: choice.slotId,
        service_id: choice.serviceId,
        client_name: `k6_${__VU}_${__ITER}`,
      },
      authParams(
        data,
        { operation: 'create_appointment' },
        EXPECT_CREATE
      )
    );

    recordResponse(res, [201, 409]);
    return;
  }

  // 5 % — POST /api/appointments/{id}/cancel
  if (bucket < 18) {
    const appointmentId = randomItem(data.appointmentIds);

    const res = http.post(
      `${BASE_URL}/api/appointments/${appointmentId}/cancel`,
      null,
      authParams(
        data,
        { operation: 'cancel_appointment' },
        EXPECT_CANCEL
      )
    );

    recordResponse(res, [200, 409]);
    return;
  }

  // 10 % — GET /api/summary
  const res = http.get(
    `${BASE_URL}/api/summary`,
    authParams(
      data,
      { operation: 'summary' },
      EXPECT_200
    )
  );

  recordResponse(res, [200]);
}

export function summaryScenario(data) {
  const res = http.get(
    `${BASE_URL}/api/summary`,
    authParams(
      data,
      { operation: 'summary' },
      EXPECT_200
    )
  );

  recordResponse(res, [200]);
}