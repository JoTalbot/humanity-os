from pathlib import Path


def test_people_access_ui_protects_the_last_active_owner_controls():
    source = (
        Path(__file__).parents[1]
        / "src"
        / "humanity_os"
        / "static"
        / "app.js"
    ).read_text(encoding="utf-8")

    required_contracts = (
        "const activeOwnerCount=members.filter(member=>",
        (
            'member.role==="owner"&&member.membership_status==="active"'
            '&&member.principal_status==="active"'
        ),
        'if(isLastActiveOwner&&value!=="owner")option.disabled=true;',
        'if(isLastActiveOwner&&value!=="active")option.disabled=true;',
        (
            'if(isLastActiveOwner&&(role.value!=="owner"||'
            'status.value!=="active"))'
        ),
        'guardHint.id="last-active-owner-guard";',
        'role.setAttribute("aria-describedby",guardHint.id);',
        'status.setAttribute("aria-describedby",guardHint.id);',
    )

    for contract in required_contracts:
        assert contract in source
