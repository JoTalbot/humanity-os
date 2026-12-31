from pathlib import Path


def test_people_access_ui_protects_the_last_active_owner_controls():
    source = (
        Path(__file__).parents[1]
        / "src"
        / "humanity_os"
        / "static"
        / "app.js"
    ).read_text(encoding="utf-8")

    assert "const activeOwnerCount=members.filter(member=>" in source
    assert 'member.role==="owner"&&member.membership_status==="active"&&member.principal_status==="active"' in source
    assert 'if(isLastActiveOwner&&value!=="owner")option.disabled=true;' in source
    assert 'if(isLastActiveOwner&&value!=="active")option.disabled=true;' in source
    assert 'if(isLastActiveOwner&&(role.value!=="owner"||status.value!=="active"))' in source
    assert 'guardHint.id="last-active-owner-guard";' in source
    assert 'role.setAttribute("aria-describedby",guardHint.id);' in source
    assert 'status.setAttribute("aria-describedby",guardHint.id);' in source
