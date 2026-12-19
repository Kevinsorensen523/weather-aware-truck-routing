import { levels, localTime } from './planning.js'

// Illustrative trip for exploring the controls without calling the external services.
// Road geometry and checkpoint positions come from real OSRM routes (Denver → Kansas City);
// the weather and risk values are illustrative. Live results always come from the planner.
const examples = [
  {
    summary: 'I-70',
    // Real roads from the same OSRM route: [road, from mile, to mile, other names].
    roads: [['North Speer Boulevard',0.4,2.2,[]],['I-25',2.2,3.4,['North Valley Highway']],['Grand Army of the Republic Highway',3.4,4.7,[]],['I-70',4.7,600.6,['Tuskegee Airmen Memorial Highway','Dwight D. Eisenhower Highway']],['I-670',600.6,602.5,['Jay B. Dillingham Freeway']],['West 12th Street',602.6,603,[]]], distance: 603, minutes: 619, average: 250 / 603,
    high: 0, severe: 0, risk: '00001111000000',
    // Checkpoints every 50 mi along the road, from the same OSRM route.
    checkpoints: [
      [39.7385,-104.9903],[39.6937,-104.1465],[39.2708,-103.5145],[39.2943,-102.5866],[39.3295,-101.6609],[39.1809,-100.8606],
      [39.0234,-100.0029],[38.8718,-99.1078],[38.8483,-98.1839],[38.9295,-97.2821],[39.0652,-96.4003],[39.0182,-95.5105],
      [39.0954,-94.6253],[39.0997,-94.5786]],
    // Real road geometry from OSRM (driving profile), simplified for drawing.
    geometry: [
      [39.7385,-104.9903],[39.7369,-104.9957],[39.7549,-105.0108],[39.7794,-104.9878],[39.7781,-104.8958],[39.7697,-104.8036],
      [39.7401,-104.7302],[39.7381,-104.412],[39.7294,-104.2782],[39.6868,-104.1249],[39.6645,-104.0869],[39.6298,-104.0511],
      [39.5315,-103.9908],[39.4751,-103.9446],[39.3617,-103.8768],[39.3413,-103.8448],[39.306,-103.8198],[39.2808,-103.7692],
      [39.2732,-103.7349],[39.2729,-103.6838],[39.2609,-103.6604],[39.2673,-103.6195],[39.2646,-103.5516],[39.2766,-103.4785],
      [39.2871,-103.1368],[39.2867,-103.071],[39.2725,-102.9947],[39.2932,-102.8783],[39.294,-102.2717],[39.3102,-102.2373],
      [39.3291,-102.0647],[39.3304,-101.3957],[39.3661,-101.313],[39.3646,-101.0413],[39.359,-101.0279],[39.3193,-100.9912],
      [39.3073,-100.9664],[39.1985,-100.88],[39.1127,-100.7989],[39.1114,-100.4923],[39.0971,-100.4149],[39.097,-100.3275],
      [39.024,-100.1679],[39.0227,-99.9304],[38.9811,-99.7269],[38.9788,-99.6918],[38.9504,-99.5962],[38.9494,-99.5248],
      [38.922,-99.4246],[38.9206,-99.3789],[38.8786,-99.2721],[38.878,-99.1271],[38.8623,-99.0805],[38.864,-98.8426],
      [38.8569,-98.8068],[38.8571,-98.5643],[38.8486,-98.4905],[38.8479,-98.22],[38.8488,-98.1604],[38.8675,-98.0923],
      [38.8782,-98.0149],[38.8765,-97.6079],[38.9017,-97.5511],[38.9078,-97.4278],[38.9284,-97.3881],[38.9295,-97.2781],
      [38.9434,-97.1976],[38.9442,-97.1477],[38.9896,-97.032],[39.0005,-96.9174],[38.9995,-96.8524],[39.0243,-96.8108],
      [39.0351,-96.7717],[39.0584,-96.7461],[39.0653,-96.6849],[39.0656,-96.1945],[39.0581,-96.1663],[39.0579,-95.8533],
      [39.0503,-95.8172],[39.0541,-95.7557],[39.0668,-95.7315],[39.0705,-95.7065],[39.0582,-95.6718],[39.0418,-95.6709],
      [39.0349,-95.6518],[39.0297,-95.5674],[39.0018,-95.431],[38.9975,-95.2894],[38.9898,-95.2564],[38.9973,-95.1842],
      [39.0444,-95.0922],[39.0668,-95.0333],[39.105,-94.8479],[39.1051,-94.6835],[39.0917,-94.6317],[39.0994,-94.6216],
      [39.0997,-94.5786]],
  },
  {
    summary: 'I-76 · I-80',
    // Real roads from the same OSRM route: [road, from mile, to mile, other names].
    roads: [['North Speer Boulevard',0.4,2.2,[]],['I-25',2.2,7.1,['North Valley Highway']],['I-76',7.1,116.3,['Heartland Expressway']],['CO-63',116.3,119.4,[]],['I-76-Business',119.4,125.3,['US Highway 6']],['US-6',126.1,128.5,['East Chestnut Street']],['I-76',128.5,190.5,[]],['I-80',190.5,484.6,[]],['US-77',484.6,485.7,['Homestead Expressway']],['Rosa Parks Way',485.7,487.6,[]],['Capitol Parkway',489.3,490.3,[]],['South 40th Street',491.2,493.1,[]],['Nebraska Parkway',493.1,500.1,[]],['N-2',500.1,536.8,['Nebraska Highway 2','Rokeby Road']],['US-75',536.8,538.2,['Highway 75']],['N-2',538.2,540.6,['Highway 2']],['IA-2',540.6,544.0,['State Highway 2']],['I-29',544.0,675.7,[]],['US-169',675.7,680.9,['Arrowhead Trafficway']]], distance: 681, minutes: 727, average: 450 / 681,
    high: 150, severe: 0, risk: '001122100000000',
    // Checkpoints every 50 mi along the road, from the same OSRM route.
    checkpoints: [
      [39.7385,-104.9903],[40.1708,-104.3592],[40.3339,-103.4714],[40.8117,-102.8406],[41.0675,-101.9673],[41.1382,-101.0289],
      [40.9048,-100.1421],[40.6763,-99.2619],[40.8243,-98.3529],[40.8211,-97.3977],[40.7117,-96.5438],[40.612,-95.6908],
      [40.0554,-95.1576],[39.4726,-94.7876],[39.0997,-94.5786]],
    // Real road geometry from OSRM (driving profile), simplified for drawing.
    geometry: [
      [39.7385,-104.9903],[39.7369,-104.9957],[39.756,-105.0107],[39.7723,-104.9899],[39.8197,-104.9791],[39.8272,-104.9463],
      [39.8769,-104.895],[39.8834,-104.8718],[39.916,-104.8139],[40.0065,-104.7076],[40.0757,-104.6452],[40.1041,-104.5971],
      [40.1101,-104.5328],[40.1202,-104.5039],[40.1644,-104.4451],[40.1716,-104.3418],[40.2316,-104.168],[40.2325,-104.0921],
      [40.2453,-104.0587],[40.2501,-104.0188],[40.2435,-103.9046],[40.2653,-103.8589],[40.2627,-103.7547],[40.269,-103.5981],
      [40.2764,-103.5699],[40.4109,-103.3441],[40.4996,-103.2602],[40.5441,-103.2696],[40.5516,-103.2583],[40.6262,-103.2067],
      [40.6184,-103.187],[40.6217,-103.171],[40.6641,-103.1308],[40.7532,-102.9786],[40.8168,-102.828],[40.9245,-102.4473],
      [40.925,-102.3468],[40.9374,-102.3018],[40.9856,-102.2092],[41.0142,-102.176],[41.0361,-102.1356],[41.061,-102.0286],
      [41.0633,-101.987],[41.0993,-101.7834],[41.1138,-101.7376],[41.1204,-101.6214],[41.117,-101.5429],[41.1037,-101.4721],
      [41.1175,-101.2628],[41.1386,-101.1994],[41.1348,-100.9501],[41.113,-100.8202],[41.1121,-100.77],[41.0841,-100.6168],
      [41.0558,-100.5475],[41.0475,-100.5028],[40.9974,-100.3636],[40.9883,-100.31],[40.9629,-100.2764],[40.916,-100.1713],
      [40.8112,-99.9017],[40.752,-99.7816],[40.7365,-99.721],[40.7086,-99.6678],[40.6906,-99.5613],[40.6949,-99.4401],
      [40.6903,-99.3414],[40.6723,-99.2201],[40.6699,-99.0174],[40.6902,-98.9388],[40.6952,-98.8689],[40.7217,-98.7647],
      [40.7261,-98.6728],[40.7956,-98.504],[40.8231,-98.4068],[40.8193,-98.3844],[40.8256,-98.3412],[40.821,-98.3054],
      [40.8217,-96.8259],[40.8162,-96.7579],[40.8025,-96.7456],[40.8092,-96.7041],[40.8136,-96.7041],[40.809,-96.6889],
      [40.7907,-96.6633],[40.7627,-96.6634],[40.717,-96.572],[40.7066,-96.5636],[40.7117,-96.5535],[40.7114,-96.3056],
      [40.6824,-96.2625],[40.6825,-96.2023],[40.673,-96.1867],[40.6681,-96.15],[40.677,-96.0363],[40.6749,-95.928],
      [40.6531,-95.8633],[40.6562,-95.8438],[40.6875,-95.8148],[40.6891,-95.7842],[40.6418,-95.7401],[40.5822,-95.6504],
      [40.5174,-95.6037],[40.4563,-95.5845],[40.373,-95.5368],[40.3422,-95.5036],[40.3083,-95.4932],[40.2705,-95.4646],
      [40.2128,-95.3801],[40.19,-95.3565],[40.1812,-95.3169],[40.1494,-95.2476],[40.1231,-95.2338],[40.1066,-95.2164],
      [40.0799,-95.2073],[39.9764,-95.0213],[39.9669,-94.9717],[39.9156,-94.9043],[39.8552,-94.807],[39.7429,-94.7889],
      [39.3849,-94.7893],[39.3493,-94.7573],[39.3135,-94.6897],[39.2936,-94.6843],[39.2596,-94.6597],[39.2377,-94.6584],
      [39.2225,-94.6493],[39.1915,-94.6161],[39.183,-94.5944],[39.1526,-94.5867],[39.1144,-94.5909],[39.1066,-94.5881],
      [39.1061,-94.578],[39.0997,-94.5786]],
  },
  {
    summary: 'US-50 · KS-156', distance: 683,
    // Real roads from the same OSRM route (I-70, US-40, US-287 to Lamar, then US-50, KS-156, US-56, I-35).
    roads: [['North Speer Boulevard',0.4,2.2,[]],['I-25',2.2,3.4,['North Valley Highway']],['Grand Army of the Republic Highway',3.4,4.7,[]],['I-70',4.7,93.0,['Dwight D. Eisenhower Highway']],['US-40',93.0,160.3,[]],['US-287',160.3,203.5,[]],['US-50',203.5,310.1,['East Olive Street']],['KS-156',310.5,428.9,[]],['Railroad Avenue',428.9,431.0,[]],['US-56',432.0,531.4,['10th Street','East Santa Fe Avenue']],['KS-150',531.4,548.0,[]],['US-50',548.0,667.4,['East 6th Avenue']],['I-35',667.4,682.7,[]]], minutes: 807, average: 750 / 683,
    high: 150, severe: 100, risk: '000011223210000',
    // Checkpoints every 50 mi along the road, from the same OSRM route.
    checkpoints: [
      [39.7385,-104.9903],[39.6937,-104.1465],[39.1871,-103.5561],[38.7643,-102.8296],[38.1234,-102.7237],[38.014,-101.8805],
      [38.0031,-101.0022],[38.0731,-100.135],[38.1888,-99.2655],[38.3476,-98.4278],[38.3771,-97.5207],[38.3929,-96.6278],
      [38.4305,-95.7232],[38.7649,-94.9535],[39.0997,-94.5786]],
    // Real road geometry from OSRM (driving profile), simplified for drawing.
    geometry: [
      [39.7385,-104.9903],[39.7369,-104.9957],[39.7549,-105.0108],[39.7794,-104.9878],[39.7781,-104.8958],[39.7697,-104.8036],
      [39.7401,-104.7302],[39.7381,-104.412],[39.7294,-104.2782],[39.6863,-104.1236],[39.6645,-104.0869],[39.6298,-104.0511],
      [39.5315,-103.9908],[39.4751,-103.9446],[39.3617,-103.8768],[39.3413,-103.8448],[39.3031,-103.816],[39.2804,-103.7677],
      [39.2732,-103.7349],[39.2731,-103.6851],[39.2613,-103.662],[39.2617,-103.6458],[39.2114,-103.5982],[39.1425,-103.4899],
      [39.1228,-103.4411],[38.8385,-103.0811],[38.8244,-102.9939],[38.79,-102.9328],[38.7666,-102.8512],[38.7619,-102.7786],
      [38.6903,-102.7757],[38.6771,-102.7859],[38.4787,-102.7858],[38.4705,-102.731],[38.376,-102.7301],[38.3493,-102.7142],
      [38.3385,-102.7201],[38.2663,-102.7238],[38.1148,-102.722],[38.1087,-102.6955],[38.1155,-102.6201],[38.087,-102.6218],
      [38.0929,-102.5493],[38.0907,-102.4373],[38.0791,-102.3835],[38.0639,-102.3588],[38.0627,-102.3082],[38.0508,-102.2621],
      [38.057,-102.1685],[38.0506,-102.0524],[37.9438,-101.5797],[37.9442,-101.2614],[37.9728,-101.1923],[37.9745,-101.1492],
      [38.003,-101.1131],[38.0037,-100.8441],[37.9895,-100.8387],[37.9887,-100.8309],[38.0043,-100.8119],[38.0608,-100.6931],
      [38.059,-100.2282],[38.0733,-100.2058],[38.073,-99.9927],[38.0878,-99.972],[38.0937,-99.7617],[38.1007,-99.7414],
      [38.1292,-99.7138],[38.133,-99.6959],[38.1494,-99.6721],[38.1597,-99.6441],[38.1601,-99.6216],[38.1895,-99.543],
      [38.1884,-99.0879],[38.2542,-99.0023],[38.3468,-98.8113],[38.3554,-98.7651],[38.3614,-98.7651],[38.3642,-98.63],
      [38.3473,-98.5488],[38.3477,-98.1922],[38.3765,-98.1225],[38.3773,-97.8695],[38.377,-97.8195],[38.3639,-97.7734],
      [38.371,-97.6094],[38.3767,-97.5948],[38.3771,-97.3904],[38.3759,-97.3719],[38.3625,-97.3495],[38.3628,-97.1168],
      [38.3558,-97.0986],[38.363,-97.0629],[38.3622,-96.6604],[38.3988,-96.6192],[38.4065,-96.3095],[38.4124,-96.2699],
      [38.4038,-96.1853],[38.4108,-96.1346],[38.4082,-95.9807],[38.4142,-95.9301],[38.4279,-95.8855],[38.426,-95.7418],
      [38.453,-95.6155],[38.4536,-95.5727],[38.5036,-95.4344],[38.5252,-95.4075],[38.5326,-95.3826],[38.5517,-95.3563],
      [38.5848,-95.2418],[38.5937,-95.2339],[38.6279,-95.2319],[38.6365,-95.2256],[38.6973,-95.0997],[38.7091,-95.0599],
      [38.7417,-95.0119],[38.757,-94.9681],[38.8192,-94.867],[38.8719,-94.7955],[38.9015,-94.7828],[38.9949,-94.6963],
      [39.0353,-94.6852],[39.0494,-94.6406],[39.0734,-94.6168],[39.0769,-94.5954],[39.1001,-94.5884],[39.0997,-94.5786]],
  }
]
const winds = [14, 29, 39, 48, 57]
// FMCSA stops, as the planner adds them: a 30-min break after 8 h and a 10-h rest after 11 h of driving.
const STOP_RULES = [{ kind: 'break', after: 8, hours: 0.5 }, { kind: 'rest', after: 11, hours: 10 }]

function sampleStops(trip) {
  const driveHours = trip.minutes / 60
  return STOP_RULES.filter(rule => rule.after < driveHours).map(rule => ({
    ...rule, mile: Math.round(rule.after / driveHours * trip.distance * 10) / 10,
  }))
}

// Hours after departure when the truck reaches `mile` (driving time plus earlier stops).
function elapsedAt(trip, stops, mile) {
  const driving = mile / trip.distance * trip.minutes / 60
  // A stop exactly at `mile` has not started yet: that is the arrival time.
  return driving + stops.filter(stop => stop.mile < mile).reduce((sum, stop) => sum + stop.hours, 0)
}

function sampleRoads(trip) {
  return trip.roads.map(([road, from, to, names]) =>
    ({ road, from_mile: from, to_mile: to, miles: Math.round((to - from) * 10) / 10, names }))
}

// Hours before the sample weather at a point is unrelated to its checkpoint; Severe at most.
const SAMPLE_DRIFT_HOURS = 6
const SAMPLE_MAX_LEVEL = 3

export function sampleTrip() {
  const departure = new Date()
  departure.setMinutes(0, 0, 0)
  departure.setHours(departure.getHours() + 2)
  const at = hours => new Date(+departure + hours * 3600000).toISOString()
  const offsets = Array.from({ length: 49 }, (_, i) => i)
  const input = { origin: 'Denver, CO', destination: 'Kansas City, MO', load: '28000',
    departure: localTime(departure), interval: 50 }
  const routes = examples.map((trip, id) => {
    const stops = sampleStops(trip)
    const roads = sampleRoads(trip)
    const totalHours = elapsedAt(trip, stops, trip.distance)
    const checkpoints = trip.checkpoints.map(([lat, lon], index) => {
      const level = Number(trip.risk[index])
      const rainLevel = [0, 0, 1, 2][level]
      const mile = Math.min(index * 50, trip.distance)
      return {
        lat, lon, index, mile, eta: at(elapsedAt(trip, stops, mile)),
        road: roads.find(r => r.from_mile <= mile && mile <= r.to_mile)?.road ?? '',
        speed_mph: Math.round(trip.distance / (trip.minutes / 60)),
        driving_hours: Math.round(mile / trip.distance * trip.minutes / 60 * 100) / 100,
        elapsed_hours: Math.round(elapsedAt(trip, stops, mile) * 100) / 100,
        risk: {
          overall: { level, label: levels[level] },
          wind: { level, label: levels[level] },
          rain: { level: rainLevel, label: levels[rainLevel] },
          snow: { level: 0, label: levels[0] },
          drivers: level ? ['wind'] : [],
        },
        weather: { wind_mph: winds[level] + index % 3, rain_in_hr: level * 0.09, snow_in_hr: 0,
          forecast_time: at(Math.round(elapsedAt(trip, stops, mile))),
          forecast_offset_minutes: Math.round((Math.round(elapsedAt(trip, stops, mile)) - elapsedAt(trip, stops, mile)) * 60) },
      }
    })
    return {
      route_id: id, label: 'Route ' + 'ABC'[id], is_travelable: true, is_recommended: id === 0,
      geometry: trip.geometry, summary: trip.summary, distance_miles: trip.distance,
      arrival_eta: at(totalHours), duration_seconds: Math.round(totalHours * 3600), average_risk: trip.average,
      duration_hours: Math.round(totalHours * 100) / 100, driving_hours: Math.round(trip.minutes / 60 * 100) / 100,
      roads,
      rest_stops: stops.map(stop => {
        const near = trip.checkpoints[Math.round(stop.mile / 50)] ?? trip.checkpoints.at(-1)
        const starts = elapsedAt(trip, stops, stop.mile)
        return { kind: stop.kind, mile: stop.mile, lat: near[0], lon: near[1],
          road: roads.find(r => r.from_mile <= stop.mile && stop.mile <= r.to_mile)?.road ?? '',
          starts: at(starts), ends: at(starts + stop.hours), duration_hours: stop.hours }
      }),
      alerts: id === 2 ? [{ id: 'sample-wind', event: 'High Wind Warning', severity: 'Severe',
        headline: 'High Wind Warning (illustrative)', area: 'Illustrative sample area',
        starts: at(0), ends: at(12), from_mile: 300, to_mile: 450 }] : [],
      segment_miles: { High: trip.high, Severe: trip.severe, Unknown: 0 },
      checkpoints,
      heatmap: {
        points: checkpoints, hours: offsets.map(at), hour_offsets: offsets,
        // Each point matches its checkpoint when the truck passes and drifts further from it with time.
        risk: checkpoints.map(({ risk, elapsed_hours: passes }, i) => offsets.map(h => {
          const drift = Math.min(1, Math.abs(h - Math.round(passes)) / SAMPLE_DRIFT_HOURS)
          const level = risk.overall.level + Math.round(drift * (1.8 * Math.sin(i / 2 - h / 5) + Math.cos(id + h / 3)))
          return Math.min(SAMPLE_MAX_LEVEL, Math.max(0, level))
        })),
      },
    }
  })
  const departures = [0, 3, 6, 12, 24].map(hours => ({
    offset_hours: hours, departure_datetime: at(hours), route_id: 0, label: 'Route A',
    is_eligible: true, is_best: hours === 0, max_risk_level: { level: hours === 6 ? 2 : 1, label: levels[hours === 6 ? 2 : 1] },
    average_risk: 0.41, severe_miles: 0, high_miles: hours === 6 ? 50 : 0, no_travel_miles: 0,
  }))
  return { input, plan: { routes, sample: true,
    advisory: 'Route A avoids all High and Severe miles and has the shortest travel time.',
    departure_options: departures,
    departure_advice: 'Departing at the requested time is already the safest of the times checked (+3 h, +6 h, +12 h, +24 h).',
    alerts_status: 'ok', timing_model: { truck_max_speed_mph: 65, rest_breaks: true } } }
}
