// A team preview can be a different actor with its animation update suspended.
// Drive only the real generated widget and the owner; never tick the preview.
if(TeamProbe){
    const int32 Result=[&]()->int32{
        PumpWidget();
        auto* Widget=View();
        SP_REQUIRE(Widget && Widget->IsInViewport(),"team preview observer is active");
        for(int K=0;K<4;++K)Widget->Tick(FGeometry(),1.f/60.f);
        const auto& ConfigRoute=Config.Routes[Config.Local];
        const int32 N=Target->GetNumLODs();
        SP_REQUIRE(N>0 && (!TestFive || N==ConfigRoute.LODs),"formation preview LOD count");
        auto* Frozen=SpawnPreview(W->SpawnActor<AActor>(),Mesh,true);
        auto* Second=SpawnPreview(W->SpawnActor<APawn>(),Mesh,true);
        auto* Other=NewObject<USkeletalMeshComponent>(W->SpawnActor<AActor>());
        Other->RegisterComponent();
        auto Drive=[&](){
            for(int32 Frame=0;Frame<60;++Frame){
                W->RealTimeSeconds+=1./60.;
                Target->SetLastRenderTime(W->GetTimeSeconds());
                if(Widget)Widget->Tick(FGeometry(),1.f/60.f);
            }
        };
        for(int32 Stage=0;Stage<3;++Stage){
            for(const auto& Pair:ConfigRoute.VisibilityFollowers){
                for(int32 L=0;L<N;++L){
                    const bool Expected=Stage==0||((L+Stage)%2)==0;
                    Frozen->ShowMaterialSection(Pair.Value,Pair.Value,Expected,L);
                    Frozen->ShowMaterialSection(Pair.Key,Pair.Key,!Expected,L);
                    Second->ShowMaterialSection(Pair.Value,Pair.Value,!Expected,L);
                    Second->ShowMaterialSection(Pair.Key,Pair.Key,Expected,L);
                }
            }
            Drive();
            for(const auto& Pair:ConfigRoute.VisibilityFollowers)for(int32 L=0;L<N;++L){
                const bool Expected=Stage==0||((L+Stage)%2)==0;
                const bool Actual=Frozen->IsMaterialSectionShown(Pair.Key,L);
                if(Actual!=Expected||Second->IsMaterialSectionShown(Pair.Key,L)==Expected){
                    UE_LOG(LogTemp,Error,TEXT("SP_TEAM mismatch pass=%d lod=%d source=%d target=%d expect=%d actual=%d observer=%d"),
                        Stage,L,Pair.Value,Pair.Key,Expected,Actual,Widget!=nullptr);
                    return 1;
                }
                SP_REQUIRE(Frozen->IsMaterialSectionShown(Pair.Value,L)==Expected&&
                    Second->IsMaterialSectionShown(Pair.Value,L)!=Expected,"team source slots untouched");
            }
            SP_REQUIRE(Frozen->GetDisablePostProcessBlueprint() && !Frozen->IsComponentTickEnabled() &&
                Second->GetDisablePostProcessBlueprint() && !Second->IsComponentTickEnabled(),
                "team sync preserves disabled animation and disabled post process");
        }
        SP_REQUIRE(!PC->bShowMouseCursor&&!PC->IsMoveInputIgnored()&&!PC->IsLookInputIgnored(),
                   "team sync needs no input or cursor");
        Other->UnregisterComponent();
        for(auto* M:{Frozen,Second}){auto* A=M->GetOwner();M->UnregisterComponent();A->Destroy();}
        Drive();
        auto* Late=SpawnPreview(W->SpawnActor<AActor>(),Mesh,true);
        for(const auto& Pair:ConfigRoute.VisibilityFollowers)for(int32 L=0;L<N;++L){
            Late->ShowMaterialSection(Pair.Value,Pair.Value,true,L);
            Late->ShowMaterialSection(Pair.Key,Pair.Key,false,L);
        }
        Drive();
        for(const auto& Pair:ConfigRoute.VisibilityFollowers)for(int32 L=0;L<N;++L)
            SP_REQUIRE(Late->IsMaterialSectionShown(Pair.Key,L),"team preview re-created after destruction");
        UE_LOG(LogTemp,Display,TEXT("SP_TEAM PASS copies=2 lods=%d resets=3 reentry=1 no-input=1"),N);
        return 0;
    }();
    if(auto* Widget=View())Widget->RemoveFromParent();
    CleanupWorld();
    return Result;
}
