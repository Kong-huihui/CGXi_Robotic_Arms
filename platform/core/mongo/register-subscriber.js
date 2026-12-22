if (typeof CGXI_CONFIGURED === 'undefined') throw new Error('Template: supply private lab subscriber data locally first')
db = db.getSiblingDB('open5gs')

function makeSubscriber({ imsi, k, opc }) {
  return {
    schema_version: 1,
    imsi,
    security: {
      k,
      opc,
      amf: '8000',
      sqn: NumberLong('0')
    },
    ambr: {
      downlink: { value: 1, unit: 3 },
      uplink: { value: 1, unit: 3 }
    },
    slice: [{
      sst: 1,
      sd: '000001',
      default_indicator: true,
      session: [{
        name: 'internet',
        type: 3,
        qos: {
          index: 9,
          arp: {
            priority_level: 8,
            pre_emption_capability: 1,
            pre_emption_vulnerability: 1
          }
        },
        ambr: {
          downlink: { value: 1, unit: 3 },
          uplink: { value: 1, unit: 3 }
        }
      }]
    }],
    access_restriction_data: 32,
    subscriber_status: 0,
    operator_determined_barring: 0,
    network_access_mode: 0,
    subscribed_rau_tau_timer: 12,
    __v: 0
  }
}

const subscribers = [
  makeSubscriber({
    imsi: 'REPLACE_SIM_1_IMSI',
    k: 'REPLACE_SIM_1_K',
    opc: 'REPLACE_SIM_1_OPC'
  }),
  makeSubscriber({
    imsi: 'REPLACE_SIM_2_IMSI',
    k: 'REPLACE_SIM_2_K',
    opc: 'REPLACE_SIM_2_OPC'
  })
]

for (const subscriber of subscribers) {
  db.subscribers.updateOne({ imsi: subscriber.imsi }, { $set: subscriber }, { upsert: true })
}

printjson(db.subscribers.find(
  { imsi: { $in: subscribers.map((subscriber) => subscriber.imsi) } },
  {
    _id: 0,
    imsi: 1,
    'security.k': 1,
    'security.opc': 1,
    'security.amf': 1,
    'security.sqn': 1,
    'slice.sst': 1,
    'slice.sd': 1,
    'slice.session.name': 1
  }
).sort({ imsi: 1 }).toArray())
