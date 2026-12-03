// Everything needed to answer the six questions for one failure mode ($id).
// incidents.py applies the fallbacks.
MATCH (f:FailureMode {id: $id})<-[:CAN_FAIL_AS]-(source)
RETURN
  f {.id, .name} AS failure,
  source {.id, .name, type: labels(source)[0]} AS source,
  head([(source)-[:OWNED_BY]->(t:Team) | t {.id, .name, type: 'Team'}]) AS owning_team,

  // Blast radius, strictest SLA first. A dependency hits the outcomes that depend
  // on it; an agent hits the outcomes its decisions affect.
  COLLECT {
    MATCH (o:Outcome)
    WHERE EXISTS { (o)-[:DEPENDS_ON]->(source) }
       OR EXISTS { (source)-[:PROPOSES]->(:Decision)-[:AFFECTS]->(o) }
    RETURN o {
      .id, .name, .criticality, .sla_min,
      owner: head([(o)-[:ACCOUNTABLE_TO]->(p:Person) | p {.id, .name, .title}]),
      route: COLLECT {
        MATCH (o)-[:AT_RISK_TRIGGERS]->(:EscalationPath)-[r:ROUTES_TO]->(t)
        RETURN t {.id, .name, .title, type: labels(t)[0], level: r.level, after_min: r.after_min} AS step
        ORDER BY r.level, t:Team DESC, t.id
      },
      decisions: COLLECT {
        MATCH (d:Decision)-[:AFFECTS]->(o)
        RETURN d {
          .id, .name,
          approver: head([(d)-[:BASED_ON]->(:Policy)-[:APPROVER]->(p:Person) | p {.id, .name, .title}])
        }
        ORDER BY d.id
      }
    }
    ORDER BY o.sla_min, o.id
  } AS outcomes,

  COLLECT {
    MATCH (f)-[:TRIGGERS]->(:EscalationPath)-[r:ROUTES_TO]->(t)
    RETURN t {.id, .name, .title, type: labels(t)[0], level: r.level, after_min: r.after_min} AS step
    ORDER BY r.level, t:Team DESC, t.id
  } AS route,

  head(COLLECT {
    MATCH (f)-[:RECOVERED_BY]->(p:Playbook)
    RETURN p {
      .id, .name, .duration_min,
      approver: head([(p)-[:APPROVER]->(a:Person) | a {.id, .name, .title}])
    }
    ORDER BY p.id
  }) AS playbook
